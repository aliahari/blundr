import SettingsView from '../components/SettingsView';

/** Settings, reached from the profile button in the top nav. */
export default function SettingsPage({ onSaved }: { onSaved: () => void }) {
  return <SettingsView onSaved={onSaved} />;
}
