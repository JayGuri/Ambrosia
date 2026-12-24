export const LEVELS = ['none', 'low', 'moderate', 'high', 'severe']
export const LEVEL_LABEL = { none: 'None', low: 'Low', moderate: 'Moderate', high: 'High', severe: 'Severe', scenario: 'Scenario' }
export const LEVEL_HEX = { none: '#6e87a8', low: '#b3ad94', moderate: '#e0be3c', high: '#e87c34', severe: '#f05258' }
export const REOPEN_HEX = '#b79bff' // flooded roads to reopen first
export const STATUS_HEX = { accessible: '#5fa777', limited: '#e0be3c', cut_off: '#f05258' } // facility access
export const levelIndex = (l) => Math.max(0, LEVELS.indexOf(l))
