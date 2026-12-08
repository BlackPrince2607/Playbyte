import { type ReactNode, useCallback, useEffect, useState } from "react";
import { AppState, type AppStateStatus } from "react-native";
import { decideForceUpdate, loadAppConfig, type ForceUpdateDecision } from "../lib/appConfig";
import { ForceUpdateScreen } from "../screens/ForceUpdateScreen";

type Props = { children: ReactNode };

/**
 * Blocks the rest of the app when the installed native build is below the
 * server minVersionCode. Fail-open: network errors never trap the user.
 */
export function ForceUpdateGate({ children }: Props) {
  const [decision, setDecision] = useState<ForceUpdateDecision | null>(null);

  const refresh = useCallback(async () => {
    const config = await loadAppConfig();
    setDecision(decideForceUpdate(config));
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    const onChange = (state: AppStateStatus) => {
      if (state === "active") void refresh();
    };
    const sub = AppState.addEventListener("change", onChange);
    return () => sub.remove();
  }, [refresh]);

  if (decision?.required) {
    return <ForceUpdateScreen decision={decision} />;
  }

  return <>{children}</>;
}
