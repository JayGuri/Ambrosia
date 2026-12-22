export const LEVELS = ['none', 'low', 'moderate', 'high', 'severe']
export const LEVEL_LABEL = { none: 'None', low: 'Low', moderate: 'Moderate', high: 'High', severe: 'Severe', scenario: 'Scenario' }
export const LEVEL_HEX = { none: '#6e87a8', low: '#b3ad94', moderate: '#e0be3c', high: '#e87c34', severe: '#f05258' }
export const levelIndex = (l) => Math.max(0, LEVELS.indexOf(l))
export const levelOf = (score) => (score >= 80 ? 'severe' : score >= 60 ? 'high' : score >= 40 ? 'moderate' : score >= 20 ? 'low' : 'none')
