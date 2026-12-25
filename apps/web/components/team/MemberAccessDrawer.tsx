"use client";

/**
 * One member's access, edited per person (migration 403).
 *
 * WHAT THIS REPLACES
 *     A grid of checkboxes headed "Toggle access per member per module. Changes
 *     are saved instantly. Overrides the role default for that individual."
 *     Every clause was false: the toggles went into localStorage, reaching no
 *     other user, device or server, and `core/permissions.py` had no per-member
 *     override concept, so nothing could have honoured them. A Partner who
 *     unticked Payroll for an Executive believed they had removed access. They
 *     had not, anywhere. It was left READ-ONLY rather than deleted because the
 *     need it described is real; this is that need, built.
 *
 * THREE STATES, NOT A CHECKBOX
 *     Role · Allow · Block. A checkbox has two, and the third — "no override,
 *     whatever the role says" — is the one that lets a Partner hand a
 *     permission BACK to the role after granting or blocking it. Without it the
 *     first tick would freeze today's role map into the person's row for ever,
 *     detached from the firm's own role definitions. It is also the state every
 *     member is in today, so it must be nameable.
 *
 * WHAT A BLOCK REACHES IS SAID BY THE SERVER, NOT BY THIS FILE
 *     A block is enforced by the API and by the write policies of a few
 *     tables; no table's READ policy asks the grid, so a screen that reads a
 *     table straight from the browser is not stopped by it (POST-A-005). That
 *     is a claim about the database's policies, so the sentence comes from
 *     `GET /api/identity/permission-vocabulary` (`notice`), next to the
 *     real-Postgres guard that keeps it true, and is rendered as received. An
 *     absent notice renders nothing: "not told" is not "nothing to tell".
 *
 * NOTHING IS DECIDED HERE
 *     The server resolves access (`core/permissions.resolve_permission`) and
 *     this screen renders what it is told. In particular the "effective" column
 *     is the SERVER's answer re-read after every save, not a local recompute —
 *     a browser that worked out the effect itself would be a second resolver,
 *     and the two disagreeing is exactly how the read-only grid came to lie.
 *
 * THE TICKS SIT UNDER THE MENU'S OWN NAMES (POST-A-543, the owner's decision of
 * 21-11-2026: what a Partner ticks is what a person sees on the menu and can
 *     open). The list used to be every permission the server knows, under its
 *     technical name and in the server's order, so a Partner could not tell
 *     which tick put which area on a person's menu. It is now grouped by the
 *     areas of the firm menu, read from the one table that decides them
 *     (`lib/access/permissionGroups.ts` over `screenAccess.ts`): under each
 *     area, the permissions that put it on the menu and the ones that open a
 *     screen inside it, in plain words, with what each opens. What is left
 *     over (what a person may DO inside a screen) is one group beneath.
 *
 * THE PREVIEW IS A PREVIEW, AND SAYS SO
 *     "Their menu" is the firm menu's own arithmetic over the choices in the
 *     drawer, so a Partner sees the effect of a tick before saving it. Until a
 *     save it is of a draft; after one the drawer holds the server's answer
 *     and the preview is worked from that. My practice is never on it for
 *     somebody who is not a Partner: no tick opens it.
 */

import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ShieldAlert, Lock, RotateCcw } from "lucide-react";
import { api, type MemberAccessGrid } from "@/lib/api";
import { denialNotice } from "@/lib/team/denialNotice";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { SETTINGS_GROUP, menuFor, menuGroups, menuPermissionKeys, pairWords, wouldHold } from "@/lib/access/permissionGroups";
import { AREA_NAMES } from "@/lib/guide/whereIs";
import { ALL_SCREENS } from "@/lib/navigation/screens";

type Pair = {
  resource: string;
  action: string;
  privilege_changing: boolean;
  unrevokable_for_partner: boolean;
  /** Read by the role, so it cannot be allowed for one person. Absent from a server older than this screen. */
  partners_alone?: boolean;
};

/** The three states a pair can be in, as the wire represents them. */
type Choice = "role" | "allow" | "block";
const CHOICES: { key: Choice; label: string; title: string }[] = [
  { key: "role", label: "Role", title: "No override — whatever this person's role gives them" },
  { key: "allow", label: "Allow", title: "Allowed, however junior the role" },
  { key: "block", label: "Block", title: "Refused, however senior the role" },
];

function choiceOf(overrides: Record<string, boolean>, key: string): Choice {
  if (!(key in overrides)) return "role";
  return overrides[key] ? "allow" : "block";
}

/** The wire value for a choice. `null` DELETES the row — see the API client. */
function wireValue(choice: Choice): boolean | null {
  return choice === "role" ? null : choice === "allow";
}

/** The name a firm screen has on the menus, for the line that says what a permission opens. */
const SCREEN_NAME: ReadonlyMap<string, string> = new Map(ALL_SCREENS.filter((s) => s.scope === "firm").map((s) => [s.href, s.name]));
const MENU_GROUPS = menuGroups();
const ON_THE_MENU = menuPermissionKeys();
const names = (ids: readonly string[]) => ids.map((id) => (id === SETTINGS_GROUP ? "Settings" : AREA_NAMES[id] ?? id));

/** Title Case from a snake_case resource or action, so no label list is kept here. */
function humanise(token: string): string {
  return token
    .split("_")
    .map((w) => (w.length <= 3 ? w.toUpperCase() : w[0].toUpperCase() + w.slice(1)))
    .join(" ");
}

interface Props {
  userId: string;
  /** Closed by the caller; this component never navigates. */
  onClose: () => void;
  /** Called after a successful save so the matrix behind can refresh. */
  onSaved?: (grid: MemberAccessGrid) => void;
}

export default function MemberAccessDrawer({ userId, onClose, onSaved }: Props) {
  const [vocabulary, setVocabulary] = useState<Pair[] | null>(null);
  // The server's own sentence about what a block here reaches (POST-A-005).
  // null is "not told" — an older backend, or a refused request — and renders
  // nothing; this component holds no wording of its own about it.
  const [notice, setNotice] = useState<string | null>(null);
  const [grid, setGrid] = useState<MemberAccessGrid | null>(null);
  const [draft, setDraft] = useState<Record<string, Choice>>({});
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    const [vocab, one] = await Promise.all([
      api.identity.permissionVocabulary(),
      api.identity.memberPermissions(userId),
    ]);
    // Both endpoints answer 200 with {success:false} on a refusal, so an
    // unchecked call would render an empty grid as though the person had no
    // access at all — the failure mode this codebase keeps finding.
    if (!vocab.success || !vocab.data) { setError(vocab.error ?? "Couldn't load the permission list."); return; }
    if (!one.success || !one.data) { setError(one.error ?? "Couldn't load this member's access."); return; }
    setVocabulary(vocab.data.permissions);
    setNotice(denialNotice(vocab.data.notice));
    setGrid(one.data);
    setDraft(
      Object.fromEntries(
        vocab.data.permissions.map((p) => {
          const key = `${p.resource}:${p.action}`;
          return [key, choiceOf(one.data!.overrides, key)];
        }),
      ),
    );
  }, [userId]);

  useEffect(() => {
    let cancelled = false;
    load().catch(() => { if (!cancelled) setError("Couldn't load this member's access."); });
    return () => { cancelled = true; };
  }, [load]);

  /** What has moved since the server's answer — the payload, and the dirty flag. */
  const changes = useMemo(() => {
    if (!grid || !vocabulary) return {} as Record<string, boolean | null>;
    const out: Record<string, boolean | null> = {};
    for (const p of vocabulary) {
      const key = `${p.resource}:${p.action}`;
      const was = choiceOf(grid.overrides, key);
      const now = draft[key] ?? "role";
      if (now !== was) out[key] = wireValue(now);
    }
    return out;
  }, [draft, grid, vocabulary]);

  const dirty = Object.keys(changes).length > 0;

  /** The vocabulary grouped by resource, in the order the server sent it.
   *  An array of pairs rather than a Map, because the build targets a
   *  JS version whose Map iterator needs downlevelIteration and the grouping
   *  is the only thing wanted here. */
  const byResource = useMemo<Array<[string, Pair[]]>>(() => {
    const order: string[] = [];
    const groups: Record<string, Pair[]> = {};
    for (const p of vocabulary ?? []) {
      if (!groups[p.resource]) { groups[p.resource] = []; order.push(p.resource); }
      groups[p.resource].push(p);
    }
    return order.map((r) => [r, groups[r]]);
  }, [vocabulary]);

  async function save() {
    if (!dirty || saving) return;
    setSaving(true);
    setError(null);
    try {
      const res = await api.identity.setMemberPermissions(userId, changes);
      if (!res.success || !res.data) {
        setError(res.error ?? "Couldn't save those changes.");
        return;
      }
      setGrid(res.data);
      setDraft(
        Object.fromEntries(
          (vocabulary ?? []).map((p) => {
            const key = `${p.resource}:${p.action}`;
            return [key, choiceOf(res.data!.overrides, key)];
          }),
        ),
      );
      onSaved?.(res.data);
    } catch {
      setError("Couldn't save those changes.");
    } finally {
      setSaving(false);
    }
  }

  function resetAll() {
    setDraft((d) => Object.fromEntries(Object.keys(d).map((k) => [k, "role" as Choice])));
  }

  const isPartner = grid?.role === "Partner";

  /** The server's description of each permission, by "resource:action". */
  const described = useMemo(() => new Map((vocabulary ?? []).map((p) => [`${p.resource}:${p.action}`, p])), [vocabulary]);
  /** What a person may do inside a screen: every permission that puts nothing on a menu, grouped by resource. */
  const insideScreens = useMemo(
    () => byResource
      .map(([resource, pairs]) => [resource, pairs.filter((p) => !ON_THE_MENU.has(`${p.resource}:${p.action}`))] as [string, Pair[]])
      .filter(([, pairs]) => pairs.length > 0),
    [byResource],
  );
  /** The firm menu this person would have with the choices in the drawer: the menu's own rule, over a draft. */
  const preview = useMemo(
    () => (grid ? menuFor(wouldHold(grid.role_defaults, draft), isPartner) : null),
    [grid, draft, isPartner],
  );

  /** One permission: its words, what the role gives, and the three choices. */
  function row(p: Pair, words: string, opens?: string) {
    if (!grid) return null;
    const key = `${p.resource}:${p.action}`;
    const current = draft[key] ?? "role";
    const roleGives = (grid.role_defaults[p.resource] ?? []).includes(p.action);
    const partnerFloor = isPartner && p.unrevokable_for_partner;
    const partnersAlone = !isPartner && p.partners_alone === true;
    return (
      <div key={key} data-permission={key} className="flex items-center justify-between gap-3 py-1.5 px-2 rounded hover:bg-ps-bg">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-ps-body">{words}</span>
            <span className="text-3xs text-ps-hint">{roleGives ? "role allows" : "role does not allow"}</span>
            {p.privilege_changing && (
              <span
                title="Granting this lets them change what other people can do."
                className="inline-flex items-center gap-1 text-3xs text-state-attention bg-state-attention-surface px-1.5 py-px rounded"
              >
                <ShieldAlert className="w-3 h-3" />
                changes others&apos; access
              </span>
            )}
            {partnerFloor && (
              <span
                title="A Partner cannot be blocked from this — it is what reaches this screen, so removing it would leave nobody able to put it back."
                className="inline-flex items-center gap-1 text-3xs text-ps-label bg-ps-muted px-1.5 py-px rounded"
              >
                <Lock className="w-3 h-3" />
                always on for a Partner
              </span>
            )}
            {partnersAlone && (
              <span
                title="The practice's own records and its fee billing are open to Partners only. To open them for somebody, make them a Partner."
                className="inline-flex items-center gap-1 text-3xs text-ps-label bg-ps-muted px-1.5 py-px rounded"
              >
                <Lock className="w-3 h-3" />
                Partners only
              </span>
            )}
          </div>
          {opens && <p className="text-3xs text-ps-hint mt-0.5">{opens}</p>}
        </div>
        <div className="flex shrink-0 rounded-md border border-ps-border overflow-hidden">
          {CHOICES.map((c) => {
            const disabled = (partnerFloor && c.key === "block") || (partnersAlone && c.key === "allow");
            const active = current === c.key;
            return (
              <button
                key={c.key}
                type="button"
                title={!disabled ? c.title : partnersAlone ? "Open to Partners only, so it cannot be allowed for one person." : "A Partner cannot be blocked from this."}
                disabled={disabled}
                aria-pressed={active}
                onClick={() => setDraft((d) => ({ ...d, [key]: c.key }))}
                className={[
                  "px-2 py-1 text-2xs border-r last:border-r-0 border-ps-border",
                  disabled
                    ? "text-ps-disabled cursor-not-allowed"
                    : active
                      ? c.key === "block"
                        ? "bg-state-problem text-white"
                        : c.key === "allow"
                          ? "bg-state-ready text-white"
                          : "bg-ps-muted text-ps-ink"
                      : "text-ps-label hover:bg-ps-bg",
                ].join(" ")}
              >
                {c.label}
              </button>
            );
          })}
        </div>
      </div>
    );
  }

  return (
    // The shared side sheet (POST-A-130): modal, Tab kept inside, Escape closes it, focus given back to the member's row. It keeps the
    // name it was announced by ("Member access"); the member's own name is its heading. Its close (Escape, a click beside it, its ×) is
    // held while the ticks are being saved.
    <Drawer open widthClass="sm:max-w-2xl" ariaLabel="Member access" onClose={() => { if (!saving) onClose(); }}
      title={<span className="font-sans truncate">{grid?.full_name || "Member access"}</span>}>
      <div className="flex min-h-[calc(100%-3rem)] flex-col">
        {grid && (
          <p className="px-5 pt-3 text-xs text-ps-hint">
            {grid.email}
            {grid.role ? ` · ${grid.role}` : ""}
          </p>
        )}

        <div className="px-5 py-3 border-b border-ps-border bg-ps-bg/60">
          <p className="text-xs text-ps-label">
            <strong className="font-medium text-ps-ink">Role</strong> means no override — this
            person gets whatever their role gives them, and follows it if the role changes.{" "}
            <strong className="font-medium text-ps-ink">Allow</strong> and{" "}
            <strong className="font-medium text-ps-ink">Block</strong> override it for this
            person only.
          </p>
          <p className="text-xs text-ps-hint mt-1">
            Which <em>clients</em> this person can open is set separately, under Client
            Assignments — this screen decides which parts of the product they can use.
          </p>
          {notice && (
            <p className="text-xs text-ps-label mt-1" data-testid="denial-reach-notice">
              {notice}
            </p>
          )}
        </div>

        {error && (
          <div className="px-5 py-3 border-b border-ps-border">
            <p className="text-xs text-state-problem">{error}</p>
          </div>
        )}

        <div className="flex-1 px-5 py-4 space-y-5">
          {!vocabulary || !grid ? (
            <LoadingRegion label="Loading this member's access"><SkeletonText lines={3} /></LoadingRegion>
          ) : (
            <>
              {preview && (
                <div className="rounded-md border border-ps-border bg-ps-bg/60 px-3 py-2.5" data-menu-preview>
                  <p className="text-xs font-semibold text-ps-ink">
                    {dirty ? "Their menu once you save" : "Their menu now"}
                  </p>
                  <p className="text-xs text-ps-body mt-1" data-menu-preview-main>{names(preview.main).join(" · ")}</p>
                  {preview.more.length > 0 && (
                    <p className="text-xs text-ps-label mt-0.5" data-menu-preview-more>
                      Under More: {names(preview.more).join(" · ")}
                    </p>
                  )}
                  <p className="text-3xs text-ps-hint mt-1.5">
                    Home is on everyone&apos;s menu. My practice is a Partner&apos;s alone and no permission here opens it.
                    {dirty ? " This is a preview of the choices below; nothing has changed until you save." : ""}
                  </p>
                </div>
              )}

              {MENU_GROUPS.map((group) => {
                const rows = group.permissions.filter((mp) => described.has(`${mp.resource}:${mp.action}`));
                if (rows.length === 0) return null;
                const area = group.areaId === SETTINGS_GROUP ? "Settings" : (AREA_NAMES[group.areaId] ?? group.areaId);
                return (
                  <div key={group.areaId} data-menu-group={group.areaId}>
                    <h3 className="text-xs font-semibold text-ps-ink">{area}</h3>
                    <p className="text-3xs text-ps-hint mb-2">
                      {group.areaId === SETTINGS_GROUP
                        ? "Settings is on everybody's menu: each person has their own profile and password there. Each permission below opens the Settings pages named beside it. Seeing a page and changing what is on it are two permissions; the one that changes it is under \u201cWhat they may do inside a screen\u201d."
                        : group.areaNeeds === "any"
                        ? `${area} is on their menu when at least one of the permissions marked "puts ${area} on the menu" is allowed.`
                        : `${area} is on their menu when the permission marked "puts ${area} on the menu" is allowed.`}
                    </p>
                    <div className="space-y-1">
                      {rows.map((mp) => {
                        // An address with no name on a menu (an older address that still opens) is not a thing a Partner can look for.
                        const opened = mp.screens.map((href) => SCREEN_NAME.get(href)).filter((name): name is string => !!name);
                        const parts = [
                          mp.opensTheArea ? `Puts ${area} on the menu.` : "",
                          opened.length > 0 ? `Opens: ${opened.join(", ")}.` : "",
                          mp.alsoIn.length > 0 ? `The same permission also decides ${names(mp.alsoIn).join(", ")}.` : "",
                        ].filter(Boolean);
                        return row(described.get(`${mp.resource}:${mp.action}`)!, pairWords(mp.resource, mp.action), parts.join(" "));
                      })}
                    </div>
                  </div>
                );
              })}

              {insideScreens.length > 0 && (
                <details data-inside-screens>
                  <summary className="text-xs font-semibold text-ps-ink cursor-pointer">
                    What they may do inside a screen ({insideScreens.reduce((n, [, pairs]) => n + pairs.length, 0)} permissions)
                  </summary>
                  <p className="text-3xs text-ps-hint mt-1 mb-3">
                    These put nothing on a menu. They decide what a person may add, change, approve or delete on a screen
                    they can already open, in the words a person is shown when they are refused.
                  </p>
                  <div className="space-y-5">
                    {insideScreens.map(([resource, pairs]) => (
                      <div key={resource}>
                        <h4 className="text-xs font-medium text-ps-ink mb-2">{humanise(resource)}</h4>
                        <div className="space-y-1">{pairs.map((p: Pair) => row(p, pairWords(p.resource, p.action)))}</div>
                      </div>
                    ))}
                  </div>
                </details>
              )}
            </>
          )}
        </div>

        <div className="sticky bottom-0 bg-white px-5 py-3 border-t border-ps-border flex items-center justify-between gap-3">
          <button
            type="button"
            onClick={resetAll}
            className="inline-flex items-center gap-1.5 text-xs text-ps-label hover:text-ps-ink"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            Back to role defaults
          </button>
          <div className="flex items-center gap-2">
            <span className="text-xs text-ps-hint">
              {dirty ? `${Object.keys(changes).length} change${Object.keys(changes).length === 1 ? "" : "s"}` : "No changes"}
            </span>
            <Button variant="plain" size="none" spinner={false}
              type="button"
              onClick={save}
              disabled={!dirty || saving}
              className="px-3 py-1.5 text-xs font-medium rounded-md bg-gold text-brand-dark disabled:bg-ps-disabled"
            >
              {saving ? "Saving…" : "Save"}
            </Button>
          </div>
        </div>
      </div>
    </Drawer>
  );
}
