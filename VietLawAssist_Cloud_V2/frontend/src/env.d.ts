declare const __MOCK__: boolean;
declare module "*.html?raw" {
  const content: string;
  export default content;
}
declare module "*.pdf?inline" {
  const pdf: string;
  export default pdf;
}
