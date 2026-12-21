import { useEffect } from 'react'
import { Navigate, useSearchParams } from 'react-router-dom'
import { useSession } from '../../app/session'
import { safeNext } from '../../app/Guard'
import AuthForm from './AuthForm'

const Page = ({ mode }) => {
  const status = useSession((s) => s.status)
  const [p] = useSearchParams()
  useEffect(() => { document.title = `${mode === 'signup' ? 'Create account' : 'Sign in'} · Ambrosia` }, [mode])
  if (status === 'authed') return <Navigate to={safeNext(p.get('next'))} replace />
  return <AuthForm mode={mode} />
}
export const Login = () => <Page mode="login" />
export const Signup = () => <Page mode="signup" />
