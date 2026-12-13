import { lazy, memo, Suspense } from "react";

const loadBody = () => import("./LegalMarkdownBody");
const LegalMarkdownBody = lazy(loadBody);

export function prepareMarkdown() {
  // Fetch formatting resources in parallel with the first response.
  void loadBody().catch(() => {
    /* Rendering can retry after a temporary network error. */
  });
}

export interface LegalMarkdownRendererProps {
  content: string;
  onCitationClick?: (href: string) => boolean;
}

export default memo(function LegalMarkdownRenderer(props: LegalMarkdownRendererProps) {
  if (!props.content) return null;
  return (
    <Suspense
      fallback={
        <p role="status" data-document-pending>
          Đang định dạng lời giải…
        </p>
      }
    >
      <LegalMarkdownBody {...props} />
    </Suspense>
  );
});
