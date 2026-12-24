import { Suspense } from "react";
import View from "./view";

// Server wrapper: the route param is request data, so the client view renders inside <Suspense>.
export default function Page(props: PageProps<"/outreach/[id]">) {
  return (
    <Suspense fallback={<main className="p-6 text-[13px] text-muted-foreground">Loading…</main>}>
      <View params={props.params} />
    </Suspense>
  );
}