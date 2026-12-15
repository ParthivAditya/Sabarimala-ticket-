self.addEventListener("push", function(event) {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (e) {}

  const title = data.title || "Sabarimala Ticket Alert";

  event.waitUntil(
    self.registration.showNotification(title, {
      body: data.body || "A Sabarimala update is available.",
      data: {
        url: data.url || "https://sabarimalaonline.org/"
      }
    })
  );
});

self.addEventListener("notificationclick", function(event) {
  event.notification.close();

  const url = event.notification.data.url;

  event.waitUntil(
    clients.openWindow(url)
  );
});
