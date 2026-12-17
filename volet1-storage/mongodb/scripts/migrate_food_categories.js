// for an existing database: adds the food categories and the discount fields to the validator (make migrate)
const dbName = (typeof process !== 'undefined' && process.env.MONGO_INITDB_DATABASE) || 'market_catalog';
db = db.getSiblingDB(dbName);
db.runCommand({
  collMod: 'catalog',
  validator: { $jsonSchema: {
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
  } },
  validationLevel: 'moderate', validationAction: 'error'
});
print('[migrate] validator updated on ' + dbName);
