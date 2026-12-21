import { Component } from 'react'

/** Catches render/effect crashes in a subtree and shows a recoverable message instead of a blank page. */
export default class Boundary extends Component {
  state = { err: null }
  static getDerivedStateFromError(err) { return { err } }
  componentDidCatch(err) { console.warn('Boundary caught:', err?.message || err?.name) }
  render() {
    if (this.state.err) return this.props.fallback?.(this.state.err, () => this.setState({ err: null }))
    return this.props.children
  }
}
