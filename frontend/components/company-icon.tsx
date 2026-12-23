"use client";
// A company's own favicon when one is cached (`ia favicons`), else its first letter. The letter is
// always drawn and the icon covers it once loaded, so nothing flashes or shifts.
/* eslint-disable @next/next/no-img-element -- a tiny local icon; next/image adds nothing here */
import { useState } from "react";
import { faviconUrl } from "@/lib/api";
import { cn } from "@/lib/utils";

const SIZE = { sm: "size-5 rounded-[4px] text-[10px]", row: "size-8 rounded-md text-xs", md: "size-11 rounded-lg text-base" };

// `icon` false means the API says there is none; undefined means unknown, so it is tried.
export function CompanyIcon({ id, name, icon, size = "md" }: { id: string | null; name: string; icon?: boolean; size?: keyof typeof SIZE }) {
  const [state, setState] = useState<"wait" | "ok" | "none">("wait");
  return (
    <span aria-hidden className={cn("relative grid shrink-0 place-items-center overflow-hidden bg-muted font-semibold text-muted-foreground", SIZE[size])}>
      {name.trim().charAt(0).toUpperCase() || "?"}
      {id && icon !== false && state !== "none" && (
        <img
          src={faviconUrl(id)}
          alt=""
          loading="lazy"
          onLoad={() => setState("ok")}
          onError={() => setState("none")}
          className={cn("absolute inset-0 size-full bg-white object-contain p-[14%]", state === "wait" && "opacity-0")}
        />
      )}
    </span>
  );
}
