"""
Supabase client for the FastAPI backend.

Two access modes:
  * SERVICE_ROLE  — full DB access, bypasses RLS. Used for privileged/bootstrap
    paths (auth resolution, audit/login writes, approval writes, background jobs,
    provisioning, authz decision lookups) via get_service_supabase().
  * PER-USER JWT  — anon key + caller's bearer token, so Postgres RLS applies.
    Used for all user-initiated client-scoped data access via get_supabase()
    once USE_USER_JWT is enabled (M6 cutover). A per-request ContextVar carries
    the caller's token so existing get_supabase() call sites adopt the user
    client automatically when the flag is on; with the flag off (or no token,
    e.g. background jobs) get_supabase() returns the service-role client — so the
    cutover ships dark and is reverted by the flag alone.
"""
import hashlib
import os
import logging
import threading
from collections import OrderedDict
from contextvars import ContextVar
from supabase import create_client, Client

from core import supabase_keys

_client: Client | None = None
_logger = logging.getLogger("caflow.supabase")


#: What the library is built with when the real key is of Supabase's new kind. It is in the shape the library insists on and is no key.
_IN_THE_SHAPE_THE_LIBRARY_TAKES = "not.a.key"


def _connect(url: str, key: str) -> Client:
    """`create_client`, for either kind of key (POST-A-893, `core/supabase_keys`).

    supabase-py 2.10 refuses a key that is not in the shape of a signed token, and sends whatever key it is given as a bearer token
    too, which Supabase refuses for its new keys. So for one of those the client is built with a stand-in, and the key is put on it
    before anything is sent: in `apiKey`, with no Authorization. PostgREST's and Storage's sessions are built from these headers the
    first time each is used, and the sign-in service's client reads this same dictionary, so all three carry it. (The library's later
    version that takes the new keys was tried and is not taken: the design record on engineering says why.)
    """
    if not supabase_keys.is_new_kind(key):
        return create_client(url, key)
    client = create_client(url, _IN_THE_SHAPE_THE_LIBRARY_TAKES)
    client.supabase_key = key
    client.options.headers["apiKey"] = key
    client.options.headers.pop("Authorization", None)
    return client


def _force_http1(client: Client) -> Client:
    """Rebuild PostgREST's httpx session without HTTP/2.

    WHY
        postgrest 0.18's create_session hardcodes http2=True, and h2 is
        installed, so every Supabase call multiplexes over ONE HTTP/2
        connection. _service_client() below caches a single client in a module
        global, and FastAPI runs our sync `def` endpoints in a threadpool — so
        that one connection is driven by many threads at once. The h2 state
        machine does not survive that: frames from different streams interleave
        and it ends up parsing a REQUEST's pseudo-headers as a response
        trailer. In production that surfaced as

            LocalProtocolError: Received pseudo-header in trailer
            {b':scheme', b':method', b':path', b':authority'}

        on GET /api/accounting/profit-loss, raised out of core.auth's firm
        lookup. It is load-dependent, which is why no test ever saw it.

        HTTP/1.1 sidesteps the whole class: httpx's pool gives each request its
        own connection for its duration, so there is no shared state machine to
        corrupt. We lose multiplexing, which costs nothing at our request rate
        against PostgREST.

        Rebuilding the session is the available seam — supabase 2.10's
        ClientOptions exposes timeouts and headers but not the httpx client, and
        http2 cannot be changed after construction. Every argument below mirrors
        postgrest's own create_session except http2.
    """
    session = getattr(getattr(client, "postgrest", None), "session", None)
    if session is None:  # pragma: no cover — shape changed under us
        _logger.warning("Supabase client exposes no postgrest session; leaving HTTP/2 as-is.")
        return client
    try:
        from postgrest._sync.client import SyncClient
        client.postgrest.session = SyncClient(
            base_url=session.base_url,
            headers=session.headers,
            timeout=session.timeout,
            follow_redirects=True,
            http2=False,
        )
        session.close()
    except Exception:
        # A client on HTTP/2 still works; it just carries the concurrency bug.
        # Failing to start because of this would be the worse outcome.
        _logger.exception("Could not disable HTTP/2 on the Supabase session; continuing.")
    return client


def _force_http1_storage(client: Client) -> Client:
    """The same fix for Storage, which `_force_http1` does not reach.

    WHY
        storage3 0.9 builds its own httpx session with http2=True, and supabase-py keeps ONE `SyncStorageClient` per client,
        created the first time `client.storage` is read. The shared service-role client is driven by the whole threadpool, and
        since POST-A-339 every file the API stores, signs or removes goes through it (`core/storage_door`; before that, under
        USE_USER_JWT, each request built its own client and its own Storage session). That is the situation `_force_http1`
        records for PostgREST: many threads on one HTTP/2 connection, and `LocalProtocolError: Received pseudo-header in
        trailer` under load. The library keeps the session in two attributes (`session`, and `_client` which `from_` hands to
        each bucket), so both are replaced.
    """
    try:
        from storage3.utils import SyncClient
        storage = client.storage
        session = storage.session
        replacement = SyncClient(
            base_url=session.base_url,
            headers=session.headers,
            timeout=session.timeout,
            follow_redirects=True,
            http2=False,
        )
        storage.session = replacement
        storage._client = replacement
        session.close()
    except Exception:
        # A Storage session on HTTP/2 still works; it just carries the concurrency bug.
        _logger.exception("Could not disable HTTP/2 on the Supabase Storage session; continuing.")
    return client


def _maybe_single_execute(self):
    """`.maybe_single().execute()` as every caller in this codebase reads it.

    WHY
        postgrest 0.18's SyncMaybeSingleRequestBuilder.execute returns None —
        not a response carrying `data=None` — when the query matches no row.
        All 112 call sites were written the other way round
        (`...maybe_single().execute().data`, then `if not row: 404`), so the
        first request to meet a genuinely absent row — a firm that never saved
        its branding, a client with no statutory identity, a month with no
        payroll run — raised AttributeError: 'NoneType' object has no attribute
        'data' and surfaced as a bare 500 instead of the 404 or empty state
        written right beneath it. Confirmed live on 27-09-2026 on
        assert_payroll_enabled for a client with no client_payroll_settings row.

        The same function had a second defect: any OTHER APIError raised inside
        it was swallowed and replaced by a generic "Missing response" (code
        204), so a real refusal — a 42501, a 23505 — reached
        core.exceptions.document_failure_detail with its SQLSTATE gone. Here
        the original error is re-raised unchanged.

        Zero rows is recognised the way postgrest itself recognises it (PGRST116
        with "The result contains 0 rows"); more than one row is still an error,
        which is what maybe_single promises.
    """
    from postgrest._sync.request_builder import SyncSingleRequestBuilder
    from postgrest.base_request_builder import SingleAPIResponse
    from postgrest.exceptions import APIError

    try:
        return SyncSingleRequestBuilder.execute(self)
    except APIError as exc:
        if exc.details and "The result contains 0 rows" in exc.details:
            return SingleAPIResponse(data=None, count=None)
        raise


_library_maybe_single_execute = None


def _install_maybe_single_fix() -> None:
    global _library_maybe_single_execute
    try:
        from postgrest._sync.request_builder import SyncMaybeSingleRequestBuilder
    except Exception:  # pragma: no cover — shape changed under us
        _logger.warning("postgrest exposes no SyncMaybeSingleRequestBuilder; maybe_single left as-is.")
        return
    if SyncMaybeSingleRequestBuilder.execute is _maybe_single_execute:
        return
    # Kept so the test can show the library's own behaviour is what this fixes.
    _library_maybe_single_execute = SyncMaybeSingleRequestBuilder.execute
    SyncMaybeSingleRequestBuilder.execute = _maybe_single_execute    # type: ignore[method-assign]    # the replacement IS the point: see the module's note


_install_maybe_single_fix()

# Per-request access token (set by middleware from the Authorization header).
# None for background jobs / unauthenticated paths.
_request_access_token: ContextVar[str | None] = ContextVar("request_access_token", default=None)


def set_request_token(token: str | None):
    """Store the caller's bearer token for the current request; returns a reset
    handle. Called by the request middleware (and cleared after the response)."""
    return _request_access_token.set(token)


def reset_request_token(handle) -> None:
    try:
        _request_access_token.reset(handle)
    except (ValueError, RuntimeError):
        pass  # the token was set in another context or already reset: nothing to restore


def _service_client() -> Client:
    """The shared SERVICE_ROLE client (bypasses RLS)."""
    global _client
    if _client is None:
        url = os.environ.get("SUPABASE_URL", "").strip()
        key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        if not url or not key:
            raise RuntimeError(
                "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set."
            )
        reach = supabase_keys.reach_of(key)
        if reach == supabase_keys.PUBLIC:
            # Row security would answer every read with nothing, and a screen would show nothing as if that were the books.
            raise RuntimeError(
                "SUPABASE_SERVICE_ROLE_KEY holds the PUBLIC key (anon or publishable). It must be the service-role key or a secret key."
            )
        if reach is None:
            _logger.warning("SUPABASE_SERVICE_ROLE_KEY is in neither shape Supabase's server keys have. Check the value in Render.")
        _logger.info(
            "Initialising Supabase client — URL: %s, key: %s",
            url,
            "a secret key" if supabase_keys.is_new_kind(key) else "the older service-role kind",
        )
        _client = _force_http1_storage(_force_http1(_connect(url, key)))
    return _client


def get_service_supabase() -> Client:
    """Explicit SERVICE_ROLE accessor for privileged/bootstrap paths that must
    bypass RLS regardless of the USE_USER_JWT flag (auth resolution, audit/login
    writes, approvals, background jobs, provisioning, authz decision lookups)."""
    return _service_client()


def get_supabase() -> Client:
    """Request-scoped DB client.

    When USE_USER_JWT is enabled AND a caller token is present for this request,
    returns a per-user client (RLS enforced). Otherwise returns the service-role
    client (current behaviour). Privileged paths must use get_service_supabase()
    instead so they are never downgraded by the cutover.
    """
    from core.security_config import use_user_jwt
    if use_user_jwt():
        token = _request_access_token.get()
        if token:
            return get_user_supabase(token)
    return _service_client()


def anon_key() -> str:
    """The anon key a per-user client is built from ("" when neither name is set).

    One reader so that `get_user_supabase` and the boot-time posture check
    (core/security_posture.py) agree on what "an anon key is configured" means —
    the check exists to say whether the user-JWT path can work at all.
    """
    return os.environ.get("SUPABASE_ANON_KEY", "").strip() or os.environ.get(
        "NEXT_PUBLIC_SUPABASE_ANON_KEY", ""
    ).strip()


#: How many signed-in sessions keep a client of their own at once. A client is a few megabytes (its connection pools and their
#: TLS settings); a firm's staff signed in at the same moment is a handful, so thirty-two is room to spare and a bound.
USER_CLIENTS_KEPT = 32
_user_clients: "OrderedDict[str, Client]" = OrderedDict()
_user_clients_lock = threading.Lock()


def get_user_supabase(access_token: str) -> Client:
    """
    M6 (staged) — the Supabase client authenticated as the END USER (anon key + the caller's access token), so Postgres RLS is
    enforced on the backend's DB access too. This is the seam for the per-user-JWT cutover.

    ONE CLIENT PER SIGNED-IN SESSION, KEPT (7-12-2026). It used to be built afresh on every call, and a request calls for its client
    several times (each service asks `get_supabase()`), so each request built several clients, each with its own connection pools
    and TLS settings, never closed. On Render's 512 MB instance that ran the API out of memory at 11:18 IST on 7 December 2026,
    under the nightly robot's 906 requests (Render restarted it; the server was unreachable for five minutes). Measured locally on
    a synthetic load of 900 requests on forty threads: about 373 MB resident when every call built a client, about 52 MB with one
    client per session.

    Kept by the token itself, so it is still user-scoped: the same token is the same person in the same session, and a client
    is never handed to a request bearing another token. Nothing changes a client after it is built (its Authorization header
    is set here, once). The token is checked by the authentication dependency on every request before any client is asked
    for, so keeping a client lets nothing through that the check refuses; a token that has expired simply stops arriving and
    its client falls off the end of the list. A fixed number are kept, the least recently used dropped first.
    """
    key = hashlib.sha256(access_token.encode()).hexdigest()
    # Built while the lock is held: the first requests of a session arrive together (a screen asks for several things at once),
    # and building outside the lock let each of them build its own, which is the burst this exists to stop. A build happens
    # once per session, so holding the lock for it costs the other sessions a few milliseconds at most.
    with _user_clients_lock:
        client = _user_clients.get(key)
        if client is None:
            client = _build_user_supabase(access_token)
            _user_clients[key] = client
            while len(_user_clients) > USER_CLIENTS_KEPT:
                _user_clients.popitem(last=False)
        _user_clients.move_to_end(key)
        return client


def _build_user_supabase(access_token: str) -> Client:
    """Build the per-user client: anon key, the caller's token on PostgREST and on Storage, HTTP/1.1."""
    url = os.environ.get("SUPABASE_URL", "").strip()
    anon = anon_key()
    if not url or not anon:
        raise RuntimeError("SUPABASE_URL and SUPABASE_ANON_KEY must be set for user-scoped access.")
    client = _force_http1(_connect(url, anon))
    # Attach the user's JWT so PostgREST runs as the `authenticated` role and RLS
    # (auth.uid(), get_my_role(), can_access_client(), ...) applies.
    client.postgrest.auth(access_token)
    # ...and so does STORAGE. supabase-py builds its storage client lazily from
    # `options.headers`, which create_client filled with the ANON key, and
    # postgrest.auth() above changes only PostgREST's own session. So every
    # `get_supabase().storage` call under USE_USER_JWT went out as `anon`, for
    # which get_my_firm_id() is NULL, and migration 005's Documents policies —
    # `(storage.foldername(name))[1] = get_my_firm_id()::text` — refused all of
    # them: debit/credit note uploads, a purchase bill's document link, the
    # invoice-photo upload, the year-end PDF exports (storage logs showed
    # role=anon on 27-09-2026). Set here, before `storage` is first read, the
    # user's own JWT reaches storage and the firm-folder policy is what decides.
    client.options.headers["Authorization"] = f"Bearer {access_token}"
    return client


def get_request_supabase(access_token: str | None) -> Client:
    """
    Return the DB client for a user request. When the USE_USER_JWT flag is ON and
    a token is present, returns the user-scoped client (RLS enforced); otherwise
    the service-role client (current behaviour). Lets the cutover roll out behind
    a flag without touching every call site at once.
    """
    from core.security_config import use_user_jwt
    if use_user_jwt() and access_token:
        return get_user_supabase(access_token)
    return get_supabase()
