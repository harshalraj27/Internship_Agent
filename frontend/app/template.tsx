// A template remounts on navigation, so each page settles in once. CSS only: nothing is delayed.
export default function Template({ children }: { children: React.ReactNode }) {
  return <div className="page-in flex min-w-0 flex-1 flex-col">{children}</div>;
}
