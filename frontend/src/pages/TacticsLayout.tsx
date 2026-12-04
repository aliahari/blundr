import { NavLink, Outlet } from 'react-router-dom';

const tabClass = ({ isActive }: { isActive: boolean }) => `tab ${isActive ? 'tab-active' : ''}`;

/** Every page under /tactics: the review queue and Woodpecker drills, as tabs. */
export default function TacticsLayout() {
  return (
    <div>
      <div className="repertoire-head">
        <nav className="learn-tabs" aria-label="Tactics">
          <NavLink to="/tactics" end className={tabClass}>Review</NavLink>
          <NavLink to="/tactics/woodpecker" className={tabClass}>Woodpecker</NavLink>
        </nav>
      </div>
      <Outlet />
    </div>
  );
}
