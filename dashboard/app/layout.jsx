import "./style.css";
export const metadata = { title: "Relay · Scrape workspace" };
export default function Layout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
