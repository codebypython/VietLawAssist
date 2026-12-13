import { createContext, useContext, useState, type ReactNode } from "react";
import type { Catalog } from "./textbook";
interface FileState {
  file?: File;
  setFile: (f?: File) => void;
  catalog?: Catalog;
  remember: (v: Catalog) => void;
}
const Files = createContext<FileState | null>(null);
export function LocalBook({ children }: { children: ReactNode }) {
  const [file, setFile] = useState<File>();
  const [catalog, remember] = useState<Catalog>();
  return <Files.Provider value={{ file, setFile, catalog, remember }}>{children}</Files.Provider>;
}
export function useBook() {
  const ctx = useContext(Files);
  if (!ctx) throw new Error("Thiếu phiên đọc");
  return ctx;
}
