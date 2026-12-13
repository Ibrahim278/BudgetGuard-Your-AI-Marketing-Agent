import { Suspense } from "react";
import UploadView from "./UploadView";

export default function Page() {
  return (
    <Suspense fallback={<div className="py-10 text-center text-sm text-zinc-500">Loading…</div>}>
      <UploadView />
    </Suspense>
  );
}
