import { Suspense } from "react";
import View from "./view";

// Server wrapper: the route param is request data, so the client view renders inside
// <Suspense> (required with cacheComponents; otherwise the route blocks prerendering).
export default function Page(props: PageProps<"/opportunities/[id]">) {
  return (
    <Suspense fallback={<main className="p-6 text-[13px] text-muted-foreground">Loading…</main>}>
      <View params={props.params} />
    </Suspense>
  );
}
