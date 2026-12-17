// catalog collection: validation, indexes and the app user. Runs once, on the first start of the container.
const dbName = process.env.MONGO_INITDB_DATABASE || 'market_catalog';
const appUser = process.env.CATALOG_DB_USER || 'catalog_svc';
const appPwd  = process.env.CATALOG_DB_PASSWORD || 'change_me_catalog';

db = db.getSiblingDB(dbName);

// fixed fields are validated, `attributes` stays free so each category can have its own keys
db.createCollection('catalog', {
  validator: {
    $jsonSchema: {
      bsonType: 'object',
      required: ['product_id', 'name', 'category', 'price_cents', 'status'],
      properties: {
        product_id:  { bsonType: 'int' },
        name:        { bsonType: 'string', minLength: 3 },
        description: { bsonType: 'string' },
        category:    { enum: ['Audio', 'Chaussures', 'Accessoires', 'Bagagerie', 'Wearable',
                              'Produits laitiers', 'Boulangerie', 'Charcuterie', 'Plats préparés', 'Surgelés', 'Boissons', 'Fruits et légumes'] },
        price_cents: { bsonType: 'int', minimum: 0 },
        status:      { enum: ['active', 'inactive'] },
        attributes:  { bsonType: 'object' },
        discount_percent: { bsonType: 'int', minimum: 5, maximum: 70 },
        discount_until:   { bsonType: 'string' },
        created_at:  { bsonType: 'date' },
        updated_at:  { bsonType: 'date' }
      },
      additionalProperties: true
    }
  },
  validationLevel: 'moderate',
  validationAction: 'error'
});

db.catalog.createIndex({ product_id: 1 }, { unique: true, name: 'uniq_product_id' });
db.catalog.createIndex({ category: 1 }, { name: 'by_category' });
db.catalog.createIndex({ status: 1 }, { name: 'by_status' });
db.catalog.createIndex(
  { name: 'text', description: 'text' },
  { name: 'text_search', default_language: 'french', weights: { name: 10, description: 5 } }
);

// the catalog service only gets access to this database
db.createUser({ user: appUser, pwd: appPwd, roles: [{ role: 'readWrite', db: dbName }] });

print('[init] catalog ready on ' + dbName);
