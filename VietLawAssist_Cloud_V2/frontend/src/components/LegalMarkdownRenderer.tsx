import { lazy, Suspense } from "react";

const LegalMarkdownBody = lazy(() => import("./LegalMarkdownBody"));

export interface LegalMarkdownRendererProps {
  content: string;
  onCitationClick?: (href: string) => boolean;
}

export default function LegalMarkdownRenderer(props: LegalMarkdownRendererProps) {
  if (!props.content) return null;
  return (
    <Suspense fallback={<p role="status" data-document-pending>Đang định dạng lời giải…</p>}>
      <LegalMarkdownBody {...props} />
    </Suspense>
  );
}
