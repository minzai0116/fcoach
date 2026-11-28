import type { Metadata } from "next";
import { ServiceAnalytics } from "../components/ServiceAnalytics";
import { API_BASE_URL } from "../lib/apiConfig";
import "./globals.css";

const siteUrl = "https://fcoach.fun";
const apiOrigin = /^https:\/\//i.test(API_BASE_URL) ? new URL(API_BASE_URL).origin : undefined;
const siteDescription =
  "FC온라인 감독명만 입력하면 최근 경기 로그를 분석해 핵심 지표, 선수 리포트, 전술 코칭, 최근 경기 추이를 제공하는 비공식 개인 코치 서비스입니다.";

export const metadata: Metadata = {
  metadataBase: new URL(siteUrl),
  title: {
    default: "FCOACH | FC온라인 전술 코칭",
    template: "%s | FCOACH",
  },
  description: siteDescription,
  applicationName: "FCOACH",
  keywords: ["FC온라인", "FC Online", "FCOACH", "전술 코칭", "경기 분석", "선수 리포트", "랭커 비교"],
  authors: [{ name: "FCOACH", url: siteUrl }],
  creator: "FCOACH",
  publisher: "FCOACH",
  alternates: {
    canonical: "/",
  },
  icons: {
    icon: [
      { url: "/favicon.svg", type: "image/svg+xml" },
      { url: "/icon.svg", type: "image/svg+xml" },
    ],
    shortcut: "/favicon.svg",
    apple: "/apple-icon.svg",
  },
  openGraph: {
    type: "website",
    locale: "ko_KR",
    url: siteUrl,
    siteName: "FCOACH",
    title: "FCOACH | FC온라인 전술 코칭",
    description: siteDescription,
    images: [
      {
        url: "/og-image.svg",
        width: 1200,
        height: 630,
        alt: "FCOACH - FC온라인 전술 코칭",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: "FCOACH | FC온라인 전술 코칭",
    description: siteDescription,
    images: ["/og-image.svg"],
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="ko">
      {apiOrigin && <head><link rel="preconnect" href={apiOrigin} crossOrigin="anonymous" /></head>}
      <body>
        {children}
        <ServiceAnalytics />
      </body>
    </html>
  );
}
