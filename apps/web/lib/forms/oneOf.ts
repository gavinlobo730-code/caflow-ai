/** The one of a list a drop-down's value names, in the list's own type, or undefined where it names none.
 *
 * What a `<select>` hands back is any text to the type checker. A screen that told it "this is one of the route's own" with a cast could offer a choice the route
 * has never heard of, or spell one another way, and nothing said so: that is how a chart of accounts could not be imported for eighteen days (POST-A-967). The list
 * is typed as what the route takes, so a word it does not take does not compile, and what is chosen is read back out of the list. */
export function oneOf<T extends string>(list: readonly T[], value: string): T | undefined {
  return list.find((item) => item === value);
}
