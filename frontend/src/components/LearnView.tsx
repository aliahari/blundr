import { useState } from 'react';
import TacticsPractice from './TacticsPractice';
import OpeningPractice from './OpeningPractice';

/**
 * Learn: one review queue on the server, shown in two places. Tactics from
 * your games are practised as lines (TacticsPractice); opening and punish
 * cards replay a line and ask for a move (OpeningPractice, LineReview).
 */
function LearnView({ isOwner = false, initialTab = 'tactics' }: {
  isOwner?: boolean; initialTab?: 'tactics' | 'openings';
}) {
  const [tab, setTab] = useState<'tactics' | 'openings'>(initialTab);
  return (
    <div>
      <div className="learn-tabs" role="tablist" aria-label="What to review">
        <button type="button" role="tab" aria-selected={tab === 'tactics'}
          className={`tab ${tab === 'tactics' ? 'tab-active' : ''}`} onClick={() => setTab('tactics')}>
          Tactics
        </button>
        <button type="button" role="tab" aria-selected={tab === 'openings'}
          className={`tab ${tab === 'openings' ? 'tab-active' : ''}`} onClick={() => setTab('openings')}>
          Openings
        </button>
      </div>
      {tab === 'tactics' ? <TacticsPractice /> : <OpeningPractice isOwner={isOwner} />}
    </div>
  );
}

export default LearnView;
