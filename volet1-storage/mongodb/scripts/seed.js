// 6 demo products, safe to run twice (upsert on product_id). Prices in cents, same ids as the postgres seed.
const dbName = (typeof process !== 'undefined' && process.env.MONGO_INITDB_DATABASE) || 'market_catalog';
db = db.getSiblingDB(dbName);
const now = new Date();

const products = [
  { product_id: 1, name: 'Casque audio Aria X', category: 'Audio', price_cents: 8999, status: 'active',
    description: "Casque circum-aural à réduction de bruit active, autonomie longue durée.",
    attributes: { autonomie_h: 30, reduction_bruit: true, bluetooth: '5.3', poids_g: 254, couleur: 'noir' } },
  { product_id: 2, name: 'Sneakers Urban Run 42', category: 'Chaussures', price_cents: 7400, status: 'active',
    description: "Chaussure de running légère, semelle amortissante.",
    attributes: { pointure: 42, couleur: 'blanc', genre: 'homme', usage: 'running', impermeable: false } },
  { product_id: 3, name: 'Chargeur rapide 65 W', category: 'Accessoires', price_cents: 2490, status: 'active',
    description: "Chargeur GaN compact, charge rapide multi-appareils.",
    attributes: { puissance_w: 65, ports: ['USB-C', 'USB-C', 'USB-A'], technologie: 'GaN', pd: true } },
  { product_id: 4, name: 'Écouteurs sport Loop', category: 'Audio', price_cents: 3990, status: 'active',
    description: "Écouteurs intra-auriculaires résistants à la transpiration.",
    attributes: { autonomie_h: 8, bluetooth: '5.2', indice_etancheite: 'IPX5', couleur: 'bleu' } },
  { product_id: 5, name: 'Sac à dos Transit', category: 'Bagagerie', price_cents: 5900, status: 'active',
    description: "Sac à dos urbain avec compartiment ordinateur.",
    attributes: { volume_l: 22, compartiment_pc_pouces: 15.6, matiere: 'polyester recyclé', port_usb: true } },
  { product_id: 6, name: 'Montre connectée Pulse', category: 'Wearable', price_cents: 14900, status: 'active',
    description: "Montre connectée avec suivi cardiaque et GPS.",
    attributes: { taille_boitier_mm: 44, gps: true, cardio: true, autonomie_j: 7, etanche_m: 50 } }
];

for (const p of products) {
  db.catalog.updateOne({ product_id: p.product_id },
    { $set: { ...p, updated_at: now }, $setOnInsert: { created_at: now } }, { upsert: true });
}
// the catalog service hands out product ids from this counter: it must start after the seeded ids
db.counters.updateOne({ _id: 'product_id' }, { $max: { seq: 6 } }, { upsert: true });
print('[seed] ' + db.catalog.countDocuments() + ' products in ' + dbName);
