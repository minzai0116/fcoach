import { FEEDBACK_EMAIL_URL, SUPPORT_EMAIL } from "../lib/serviceContact";
import styles from "./FeedbackContact.module.css";

export function FeedbackContact({ showAddress = false }: { showAddress?: boolean }) {
  return <span className={styles.contact}>
    <a className={styles.link} href={FEEDBACK_EMAIL_URL} title={SUPPORT_EMAIL}>
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
        <rect x="3" y="5" width="18" height="14" rx="3" />
        <path d="m4 7 8 6 8-6" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      의견·건의사항 보내기
    </a>
    {showAddress && <span className={styles.address}>{SUPPORT_EMAIL}</span>}
  </span>;
}
