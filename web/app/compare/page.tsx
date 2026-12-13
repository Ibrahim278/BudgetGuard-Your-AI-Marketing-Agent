import { Suspense } from "react";
import CompareView from "./CompareView";

export default function Page() {
  return (
    <Suspense fallback={<div className="py-10 text-center text-sm text-zinc-500">Loading…</div>}>
      <CompareView />
    </Suspense>
  );
}
