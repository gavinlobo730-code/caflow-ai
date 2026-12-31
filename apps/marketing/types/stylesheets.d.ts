/**
 * A stylesheet is imported for its effect and exports nothing.
 *
 * TypeScript 6 checks that a side-effect import (`import "./globals.css"`) names something, which 5 let pass, and Next's own
 * types declare only the CSS MODULES (`*.module.css`). A `.module.css` import still gets Next's typed class map: the longer
 * pattern wins.
 */
declare module "*.css";
