import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import { Logo } from '../../components/ui'

import { CONTACT_EMAIL as CONTACT } from '../../lib/format'
const UPDATED = '22 December 2026'

const Page = ({ title, children }) => {
  useEffect(() => { document.title = `${title} · Ambrosia` }, [title])
  return (
    <div>
      <header className="flex items-center justify-between px-6 py-5 sm:px-12"><Logo /><Link to="/app" className="text-sm text-gold hover:underline">Open workspace</Link></header>
      <main id="main" className="mx-auto max-w-3xl px-6 pb-24">
        <h1 className="display pt-10 text-5xl">{title}</h1>
        <p className="mt-3 text-sm text-faint">Last updated {UPDATED}</p>
        <div className="mt-8 space-y-8 text-ivory/85 [&_h2]:display [&_h2]:text-2xl [&_li]:ml-5 [&_li]:list-disc [&_p]:mt-2 [&_ul]:mt-2 [&_ul]:space-y-1">{children}</div>
      </main>
    </div>
  )
}

const Contact = () => (CONTACT
  ? <p>Questions or requests: <a className="text-gold underline" href={`mailto:${CONTACT}`}>{CONTACT}</a>.</p>
  : <p>You can export or delete everything yourself from your <Link className="text-gold underline" to="/app/account">account page</Link>.</p>)

export function Privacy() {
  return (
    <Page title="Privacy">
      <section><h2>What we store</h2><ul>
        <li>Your account: email address, optional name, a bcrypt hash of your password (never the password), plan and today’s usage count.</li>
        <li>Your analyses: the place, dates and settings you chose, the results and their map files, and share links if you turn them on.</li>
        <li>Short server logs of requests (method, path, status, time). Share-link tokens are removed from logs. Logs contain no passwords.</li>
      </ul></section>
      <section><h2>Cookies and storage</h2><ul>
        <li><code>ambrosia_session</code>: keeps you signed in for up to 7 days. Required.</li>
        <li><code>ambrosia_device</code>: remembers that this browser signed in before, so a stranger’s failed password guesses cannot lock you out. 180 days.</li>
        <li><code>ambrosia_oauth_state</code>: only during Google sign-in, for 10 minutes, to stop forged sign-ins.</li>
        <li>A local-storage flag that a session probably exists, so the site does not ask the server needlessly.</li>
        <li>No advertising or analytics cookies, and no tracking scripts.</li>
      </ul></section>
      <section><h2>Who else sees what</h2>
        <p>To run an analysis, the server sends the area and dates (never your email) to the data providers it reads from: Microsoft Planetary Computer, Open-Meteo, OpenStreetMap’s Nominatim and Overpass services, geoBoundaries and Meta’s population data on AWS. Place searches go from your browser to Photon, run by komoot. If that fails, our server asks Photon and Nominatim, and your browser may fetch the outline of the place from Nominatim.</p>
        <p>For forecasts and district risk, your browser asks Open-Meteo for the weather at the place you chose. For lifeline access and district risk, it downloads roads and public places such as hospitals from OpenStreetMap’s Overpass servers and passes them to our server, which keeps that copy for about an hour. It also loads map tiles from the basemap provider shown under “Map credits” on the globe, and fonts from Google Fonts. Those services see your IP address, as with any web page that uses them.</p>
        <p>If you sign in with Google, Google tells us your email and name. If you pay for a plan, Razorpay handles the payment; we store the order and payment IDs, the plan and the amount, never card details. Password-reset emails go through the email provider this site is configured with.</p>
      </section>
      <section><h2>How long</h2><p>Until you delete it. Deleting an analysis removes it and its files; deleting your account removes the account, every analysis, every file and every share link at once. Backups, where the operator keeps them, age out on their own schedule.</p></section>
      <section><h2>Your choices</h2><p>From the account page you can download all your data as JSON, change your password, sign out every device, and delete your account.</p><Contact /></section>
    </Page>
  )
}

export function Terms() {
  return (
    <Page title="Terms of use">
      <section><h2>What Ambrosia is</h2><p>Ambrosia gives decision support for floods: radar-based detection, a 7-day flood signal, district risk rankings and road access checks. It is <strong>not an official warning service</strong>. Always follow your local authorities and emergency services.</p></section>
      <section><h2>No guarantee</h2><p>Results come from satellite data, weather forecasts and open maps that can be late, incomplete or wrong, and from models with the limits described on the <Link className="text-gold underline" to="/methodology">methodology page</Link>. The service is provided as is, without warranty, and may be unavailable at times. Do not rely on it alone for decisions about safety.</p></section>
      <section><h2>Your account</h2><ul>
        <li>Keep your password to yourself; you are responsible for what is done with your account.</li>
        <li>Daily analysis limits depend on your plan. Runs that fail because a data provider was down are not counted, up to a daily cap.</li>
        <li>Do not overload the service, script around its limits, or use it to harm others. Accounts that do may be suspended.</li>
      </ul></section>
      <section><h2>Your results and their data</h2><p>You may use, share and publish your results. They include data from third parties under their own licences, which the report lists under “Data sources”: for example, Copernicus Sentinel data, OpenStreetMap (ODbL) and Open-Meteo (CC BY 4.0). Keep those credits when you republish.</p></section>
      <section><h2>Changes</h2><p>These terms may change as the service does; the date above shows the last update.</p><Contact /></section>
    </Page>
  )
}
