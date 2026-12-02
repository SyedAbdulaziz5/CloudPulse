import { Activity } from "@/components/activity-icon";

export default function Home() {
  return (
    <main className="flex flex-1 items-center justify-center p-8">
      <div className="flex max-w-md flex-col gap-3 rounded-lg border border-white/10 p-6">
        <div className="flex items-center gap-2 text-sm font-medium">
          <Activity />
          CloudPulse
        </div>
        <h1 className="text-xl font-semibold">Cloud operations console</h1>
        <p className="text-sm text-neutral-400">
          Repository foundation is in place. The dashboard is built in Phase 3.
        </p>
      </div>
    </main>
  );
}
