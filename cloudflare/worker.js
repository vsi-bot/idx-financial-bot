/**
 * Cloudflare Worker (gratis): penerima perintah slash Discord /pdf /word /excel.
 * 1. Verifikasi tanda tangan Discord (wajib).
 * 2. Balas "sedang diproses" dalam < 1 detik (Discord mewajibkan balasan <= 3 detik).
 * 3. Picu GitHub workflow "perintah.yml" (repository_dispatch) yang membuat file lalu membalas lewat token interaksi.
 *
 * Secrets (Settings -> Variables and Secrets): DISCORD_PUBLIC_KEY, GH_TOKEN
 * Variable (teks biasa):                       GH_REPO = vsi-bot/idx-financial-bot
 */
export default {
  async fetch(request, env, ctx) {
    if (request.method !== "POST") return new Response("VSI Financial Bot aktif.", { status: 200 });
    const sig = request.headers.get("X-Signature-Ed25519");
    const ts = request.headers.get("X-Signature-Timestamp");
    const body = await request.text();
    if (!sig || !ts || !(await verify(env.DISCORD_PUBLIC_KEY, sig, ts + body))) {
      return new Response("tanda tangan tidak valid", { status: 401 });
    }
    const it = JSON.parse(body);
    if (it.type === 1) return json({ type: 1 });                    // PING dari Discord saat endpoint disimpan
    if (it.type !== 2) return json({ type: 4, data: { content: "Perintah tidak dikenal.", flags: 64 } });

    const cmd = it.data.name;                                        // pdf | word | excel
    const opt = Object.fromEntries((it.data.options || []).map((o) => [o.name, String(o.value)]));
    const payload = {
      cmd, kode: (opt.kode || "").toUpperCase(), periode: opt.periode || "", bahasa: opt.bahasa || "id",
      token: it.token, app_id: it.application_id, channel_id: it.channel_id,
      user: (it.member && it.member.user && it.member.user.username) || ""
    };
    ctx.waitUntil(fetch(`https://api.github.com/repos/${env.GH_REPO}/dispatches`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GH_TOKEN}`, Accept: "application/vnd.github+json",
        "User-Agent": "vsi-discord-bot", "Content-Type": "application/json"
      },
      body: JSON.stringify({ event_type: "perintah", client_payload: payload })
    }));
    return json({ type: 5 });                                        // "VSI Financial Bot sedang berpikir..."
  }
};

function json(obj) {
  return new Response(JSON.stringify(obj), { headers: { "Content-Type": "application/json" } });
}

function hex(s) {
  return new Uint8Array(s.match(/.{1,2}/g).map((b) => parseInt(b, 16)));
}

async function verify(publicKey, signature, message) {
  const data = new TextEncoder().encode(message);
  for (const alg of [{ name: "Ed25519" }, { name: "NODE-ED25519", namedCurve: "NODE-ED25519" }]) {
    try {
      const key = await crypto.subtle.importKey("raw", hex(publicKey), alg, false, ["verify"]);
      return await crypto.subtle.verify(alg.name, key, hex(signature), data);
    } catch (e) { /* coba nama algoritma lain */ }
  }
  return false;
}
