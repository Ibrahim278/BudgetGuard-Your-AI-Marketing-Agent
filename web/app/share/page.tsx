import type { Metadata } from "next";
import ShareView from "./ShareView";

// A private link: keep it out of search results and don't pass the address on.
export const metadata: Metadata = { title: "Your campaign plan · BudgetGuard", robots: { index: false, follow: false }, referrer: "no-referrer" };

export default function Page() {
  return <ShareView />;
}
