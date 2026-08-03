import { auth0 } from "@/lib/auth0";
import { DashboardShell } from "./components/DashboardShell";

export default async function Home() {
  const session = await auth0.getSession();

  if (!session) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-4">
        <a href="/auth/login?screen_hint=signup">Signup</a>
        <a href="/auth/login">Login</a>
      </div>
    );
  }

  return <DashboardShell />;
}
