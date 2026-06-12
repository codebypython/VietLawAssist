import React from "react";
import { AlertTriangle, RotateCcw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface ErrorBoundaryState {
  hasError: boolean;
  error: Error | null;
}

export class ErrorBoundary extends React.Component<
  { children: React.ReactNode },
  ErrorBoundaryState
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo): void {
    console.error("[VIETLAW_UI_BOUNDARY]", error, errorInfo);
  }

  handleReset = (): void => {
    this.setState({ hasError: false, error: null });
  };

  render(): React.ReactNode {
    if (this.state.hasError) {
      return (
        <div
          role="alert"
          className="flex flex-col items-center justify-center h-full p-8 bg-frost-canvas text-frost-primary"
        >
          <div className="frost-card max-w-xl w-full p-6 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-frost-border pb-3">
              <Badge variant="danger">
                <AlertTriangle className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                <span>Giao diện gặp ngoại lệ hiển thị</span>
              </Badge>
              <span className="fm-eyebrow">Cách ly lỗi trình duyệt</span>
            </div>
            <p className="text-sm text-frost-secondary leading-relaxed">
              Phân hệ hiển thị vừa bắt được một ngoại lệ phía trình duyệt. Dữ liệu phiên làm việc và dịch vụ suy luận phía máy chủ vẫn hoạt động bình thường.
            </p>
            {this.state.error && (
              <pre className="p-3 rounded-xl bg-frost-canvas border border-frost-border font-mono text-xs text-frost-muted overflow-x-auto break-words">
                {String(this.state.error?.message || this.state.error)}
              </pre>
            )}
            <div className="flex flex-wrap items-center justify-end gap-2.5 pt-2">
              <Button onClick={this.handleReset}>
                <RotateCcw className="h-3.5 w-3.5 stroke-[1.5]" aria-hidden="true" />
                <span>Khôi phục khung hiển thị</span>
              </Button>
              <Button variant="primary" onClick={() => window.location.reload()}>
                Tải lại ứng dụng
              </Button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

export default ErrorBoundary;
