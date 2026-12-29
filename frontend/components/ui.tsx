"use client";
import { DependencyList, useCallback, useEffect, useRef, useState } from "react";

/** A spinner that explains itself: the free server tier sleeps and can take a minute to answer the first request. */
export function Loading({ className = "pt-sub" }: { className?: string }) {
  const [slow, setSlow] = useState(false);
  useEffect(() => { const id = setTimeout(() => setSlow(true), 5000); return () => clearTimeout(id); }, []);
  return <p className={className} role="status">Loading…{slow && " The server may be waking up. This can take up to a minute."}</p>;
}

export function LoadError({ message, retry, children }: { message: string; retry: () => void; children?: React.ReactNode }) {
  return <div className="banner danger" role="alert"><p style={{ margin: "0 0 10px" }}><b>We could not load this.</b> {message}</p>
    <button className="btn" onClick={retry}>Try again</button> {children}</div>;
}

/** Load data so that every request ends in data or a visible error. Late answers to an old request are ignored. */
export function useLoad<T = any>(fn: () => Promise<T>, deps: DependencyList) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const seq = useRef(0);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(fn, deps);
  const reload = useCallback(async () => {
    const mine = ++seq.current;
    setError(null);
    try { const d = await run(); if (mine === seq.current) setData(d); }
    catch (e: any) { if (mine === seq.current) setError(e?.message || "Please try again."); }
  }, [run]);
  useEffect(() => { setData(null); reload(); return () => { seq.current++; }; }, [reload]);
  return { data, error, reload };
}
