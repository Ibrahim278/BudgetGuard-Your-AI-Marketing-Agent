import { Suspense } from "react";
import ClientView from "./ClientView";

export default function Page() {
  return (
    <Suspense fallback={<div className="py-10 text-center text-sm text-zinc-500">Loading…</div>}>
      <ClientView />
    </Suspense>
  );
}
