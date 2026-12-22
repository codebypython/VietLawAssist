import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import type { Catalog } from "./textbook";
interface FileState {
  doc?: PDFDocumentProxy;
  setDoc: (doc?: PDFDocumentProxy) => void;
  catalog?: Catalog;
  remember: (v: Catalog) => void;
}
const Files = createContext<FileState | null>(null);
export function LocalBook({ children }: { children: ReactNode }) {
  // One verified PDF per signed-in workspace, shared by the source drawer
  // and the reader. Closing it or changing accounts releases the worker.
  const [doc, setDoc] = useState<PDFDocumentProxy>();
  useEffect(() => {
    if (!doc) return;
    return () => {
      void doc.loadingTask.destroy().catch(() => {});
    };
  }, [doc]);
  const [catalog, remember] = useState<Catalog>();
  return <Files.Provider value={{ doc, setDoc, catalog, remember }}>{children}</Files.Provider>;
}
export function useBook() {
  const ctx = useContext(Files);
  if (!ctx) throw new Error("Thiếu phiên đọc");
  return ctx;
}
