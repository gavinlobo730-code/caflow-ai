import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

/**
 * The lint rules of the web app. `npm run lint` reads the app's own code (`app`, `components`, `lib`), as `next lint` did; `next lint`
 * itself is gone from Next 16.
 *
 * THE FIVE RULES THAT ARE OFF are the React Compiler's. eslint-plugin-react-hooks 7 turns them on by default because the compiler can
 * only memoise code that keeps them, and this app does not use the compiler. On the day of the move they reported about 710 places:
 *   - `set-state-in-effect` (608): a screen that reads from the server in an effect and stores the answer, which is how every screen
 *     here loads;
 *   - `refs` (73) and `immutability` (11): the latest value kept in a ref while a component draws, and a ref written through a hook's
 *     argument;
 *   - `preserve-manual-memoization` (16) and `purity` (4): only the compiler's own business, and a clock read in a click handler.
 * They come on together, with the compiler, if that is ever wanted. Every other rule of the set is on, among them the ones that find a
 * bug whatever compiles the code: a component made while another draws, JSX built inside a `try`, a hook called out of order.
 */
export default defineConfig([
  ...nextVitals,
  ...nextTs,
  globalIgnores([".next/**", "out/**", "next-env.d.ts", "vendor/**"]),
  {
    linterOptions: { reportUnusedDisableDirectives: "error" },
    rules: {
      "no-alert": "error",
      "react-hooks/set-state-in-effect": "off",
      "react-hooks/refs": "off",
      "react-hooks/immutability": "off",
      "react-hooks/preserve-manual-memoization": "off",
      "react-hooks/purity": "off",
    },
  },
]);
