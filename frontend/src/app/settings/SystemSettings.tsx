import { HardwareStatus } from "../../components/HardwareStatus";
import { Panel } from "./Panel";

export function SystemSettings() {
  return (
    <Panel label="System" title="Hardware">
      <HardwareStatus />
    </Panel>
  );
}
