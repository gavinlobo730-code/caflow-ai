// What the server's own models say a request holds, held against what a screen sends (POST-A-033).
//
// `contract/routes.generated.ts` is written from the API's own models by `scripts/write_api_contract.py` in apps/api and is never edited; a test there fails when it
// is out of date. A body is written `JSON.stringify({ … } satisfies Body<"POST /api/…">)`: the type checker refuses one the route would not take, and nothing of
// it is left in what the browser loads. The case that mattered is a field the server's model does not have: the server ignores one it does not know, so a box
// whose name had drifted was filled in, sent and lost, and the screen said "Saved".
import type { RouteAnswers, RouteBodies } from "../../contract/routes.generated.ts";

export type * from "../../contract/routes.generated.ts";

/** What one route takes, by its method and path as the server names them. */
export type Body<R extends keyof RouteBodies> = RouteBodies[R];

/** What one box of it may hold, without the "nothing": the choices of a drop-down are typed with this, so one the route does not take is refused here. */
export type Answer<R extends keyof RouteBodies, K extends keyof NonNullable<RouteBodies[R]>> = NonNullable<NonNullable<RouteBodies[R]>[K]>;

/** What one route answers, under `data`, where the route says so (`models/answers.py`): `request<ApiResp<Data<"GET /api/…">>>(…)`. The server's tests hold every
 *  answer it gives in them to the same model, so a key renamed there fails here. A stored row is the exception: its columns are the database's own, and a test's
 *  row may hold fewer. A route that is not in the list has not said yet. */
export type Data<R extends keyof RouteAnswers> = RouteAnswers[R];
