import { Link } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";

export function NotFoundPage() {
  return (
    <div>
      <PageHeader eyebrow="Not found" title="This page doesn’t exist." description="The link may be old, or the recipe may have been removed." />
      <Link
        to="/"
        className="inline-flex min-h-11 items-center justify-center rounded-full bg-forest px-5 py-2.5 text-sm font-medium text-parchment"
      >
        Go to My cookbook
      </Link>
    </div>
  );
}
