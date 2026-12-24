"use client";
import Link from "next/link";
import { use } from "react";
import { ChevronLeft } from "lucide-react";
import { JobView } from "@/components/job";
import { Page } from "@/components/ui";

export default function JobPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return (
    <Page className="max-sm:px-0">
      <Link href="/opportunities" className="inline-flex items-center gap-1 text-[13px] text-muted-foreground hover:text-foreground max-sm:px-5">
        <ChevronLeft aria-hidden className="size-4" /> All opportunities
      </Link>
      <JobView id={Number(id)} />
    </Page>
  );
}
