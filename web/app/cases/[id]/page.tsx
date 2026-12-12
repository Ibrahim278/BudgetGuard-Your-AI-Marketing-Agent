import { Suspense } from "react";
import CaseView from "./CaseView";

export default function Page() {
  return (
    <Suspense fallback={<div className="py-10 text-center text-sm text-zinc-500">Loading…</div>}>
      <CaseView />
    </Suspense>
  );
}
