import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, ApiError, type Me } from "./api";

type State = { status: "loading" } | { status: "ready"; me: Me } | { status: "denied"; reason: "not_registered" | "unverified" };

const Ctx = createContext<Me | null>(null);

export function AuthGate({ children, denied }: { children: ReactNode; denied: (reason: "not_registered" | "unverified") => ReactNode }) {
  const [state, setState] = useState<State>({ status: "loading" });

  useEffect(() => {
    api<Me>("/me")
      .then((me) => setState({ status: "ready", me }))
      .catch((e) => {
        const reason = e instanceof ApiError && e.status === 403 ? "not_registered" : "unverified";
        setState({ status: "denied", reason });
      });
  }, []);

  if (state.status === "loading") return null;
  if (state.status === "denied") return <>{denied(state.reason)}</>;
  return <Ctx.Provider value={state.me}>{children}</Ctx.Provider>;
}

export function useMe(): Me {
  const me = useContext(Ctx);
  if (!me) throw new Error("AuthGate fehlt");
  return me;
}

/** Admin/Superuser dürfen z. B. eine eigene Studien-ID vergeben; die Prüfung erfolgt serverseitig. */
export function usePrivileged(): boolean {
  const role = useMe().user.role;
  return role === "admin" || role === "superuser";
}

/** Blendet Bedienelemente aus; die verbindliche Prüfung erfolgt serverseitig. */
export function useCan(rmId: string): boolean {
  return useMe().permissions[rmId] !== "no";
}
