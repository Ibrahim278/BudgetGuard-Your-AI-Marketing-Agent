import { Suspense } from "react";
import JoinView from "./JoinView";

export default function Page() {
  return (
    <Suspense fallback={<div className="py-10 text-center text-sm text-zinc-500">Loading…</div>}>
      <JoinView />
    </Suspense>
  );
}
