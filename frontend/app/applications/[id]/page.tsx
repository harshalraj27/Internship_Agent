import { Suspense } from "react";
import View from "./view";

// Same server wrapper as /opportunities/[id]: route params need <Suspense> with cacheComponents.
export default function Page(props: PageProps<"/applications/[id]">) {
  return (
    <Suspense fallback={<main className="p-6 text-sm text-muted-foreground">Loading…</main>}>
      <View params={props.params} />
    </Suspense>
  );
}
