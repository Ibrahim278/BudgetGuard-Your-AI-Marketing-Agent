"use client";
import { useState } from "react";
import { isVideo, mediaUrl } from "@/lib/api";

/** One image or video; video seeks a little past 0 so the poster frame is not black. */
export function MediaItem({ path, alt = "", controls = false, className = "" }: { path: string; alt?: string; controls?: boolean; className?: string }) {
  if (isVideo(path))
    return <video src={`${mediaUrl(path)}#t=0.5`} controls={controls} muted playsInline preload="metadata" className={className} />;
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={mediaUrl(path)} alt={alt} loading="lazy" className={className} />;
}

/** Carousel ads carry several frames; step through them. */
export function MediaCarousel({ items, alt }: { items: string[]; alt: string }) {
  const [i, setI] = useState(0);
  if (!items.length) return <div className="grid h-full place-items-center text-xs text-zinc-500">Text only, no media</div>;
  const btn = "absolute top-1/2 -translate-y-1/2 rounded-full bg-[#fff]/90 px-2 py-0.5 text-sm text-[#111] shadow hover:bg-[#fff]";
  return (
    <div className="relative h-full w-full">
      <MediaItem path={items[i]} alt={alt} controls className="h-full w-full object-contain" />
      {items.length > 1 && (
        <>
          <button aria-label="Previous frame" className={`${btn} left-2`} onClick={() => setI((i - 1 + items.length) % items.length)}>‹</button>
          <button aria-label="Next frame" className={`${btn} right-2`} onClick={() => setI((i + 1) % items.length)}>›</button>
          <span className="absolute bottom-2 right-2 rounded bg-[#000]/60 px-1.5 text-xs text-[#fff]">{i + 1}/{items.length}</span>
        </>
      )}
    </div>
  );
}
