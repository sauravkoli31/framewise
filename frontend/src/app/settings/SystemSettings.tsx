import { HardwareStatus } from "../../components/HardwareStatus";
import { StorageStatus } from "../../components/StorageStatus";
import { Panel } from "./Panel";

export function SystemSettings() {
  return (
    <div className="space-y-4">
      <Panel label="System" title="Storage & library">
        <StorageStatus />
      </Panel>
      <Panel label="System" title="Hardware">
        <HardwareStatus />
      </Panel>
    </div>
  );
}
