"use client";
// A company's own favicon when one is cached (`ia favicons`), else its first letter.
// `icon` comes from the API, so no request is made for companies without one.
/* eslint-disable @next/next/no-img-element -- a tiny local icon; next/image adds nothing here */
import { useState } from "react";
import { faviconUrl } from "@/lib/api";
import { cn } from "@/lib/utils";

export function CompanyIcon({ id, name, icon, size = "md" }: { id: string; name: string; icon?: boolean; size?: "sm" | "md" }) {
  const [broken, setBroken] = useState(false);
  const box = size === "sm" ? "size-5 rounded text-[11px]" : "size-11 rounded-lg text-lg";
  if (icon && !broken)
    return (
      <span aria-hidden className={cn("grid shrink-0 place-items-center overflow-hidden border bg-white", box)}>
        <img
          src={faviconUrl(id)}
          alt=""
          className={size === "sm" ? "size-3.5" : "size-7"}
          onError={() => setBroken(true)}
          loading="lazy"
        />
      </span>
    );
  return (
    <span aria-hidden className={cn("grid shrink-0 place-items-center border bg-subtle font-semibold text-muted-foreground", box)}>
      {name.trim().charAt(0).toUpperCase() || "?"}
    </span>
  );
}
