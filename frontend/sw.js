/* 콕알림 서비스 워커 — 웹 푸시를 받아 알림을 띄우고, 누르면 상품 페이지를 엽니다.
   (서비스 워커 = 페이지를 닫아도 브라우저가 뒤에서 깨워 주는 작은 스크립트) */
self.addEventListener("push", event => {
  let data = {title: "콕알림", body: "새 소식이 있어요", url: "/"};
  try { data = {...data, ...event.data.json()} } catch (e) {}
  event.waitUntil(self.registration.showNotification(data.title, {
    body: data.body, data: {url: data.url}, tag: data.url, lang: "ko",
  }));
});

self.addEventListener("notificationclick", event => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/";
  const safe = /^https?:\/\//i.test(url) || url.startsWith("/") ? url : "/";   // javascript: 주소 막기
  event.waitUntil(clients.openWindow(safe));
});
