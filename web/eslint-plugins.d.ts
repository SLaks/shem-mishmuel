// `eslint-plugin-jsx-a11y-x` references `aria-query` types, which ship without .d.ts files.
declare module "aria-query" {
  export type ARIARoleDefinitionKey = string;
}
