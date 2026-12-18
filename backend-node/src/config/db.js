// MongoDB when reachable; otherwise a JSON-file store with the same small API.
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { MongoClient } = require('mongodb');
const env = require('./env');

const newId = () => crypto.randomBytes(12).toString('hex');

function matches(doc, filter) {
  return Object.entries(filter || {}).every(([k, v]) => {
    if (v && typeof v === 'object' && '$in' in v) return v.$in.includes(doc[k]);
    return doc[k] === v;
  });
}

class FileCollection {
  constructor(file) {
    this.file = file;
    this.docs = {};
    if (fs.existsSync(file)) {
      try { this.docs = JSON.parse(fs.readFileSync(file, 'utf8')); } catch { this.docs = {}; }
    }
  }
  flush() {
    // Atomic rename, retried: sync clients (OneDrive) and antivirus briefly lock files on Windows.
    const data = JSON.stringify(this.docs);
    const tmp = `${this.file}.${process.pid}.tmp`;
    for (let attempt = 0; attempt < 12; attempt++) {
      try {
        fs.writeFileSync(tmp, data);
        fs.renameSync(tmp, this.file);
        return;
      } catch (err) {
        if (!['EPERM', 'EACCES', 'EBUSY'].includes(err.code)) throw err;
        const until = Date.now() + 50 * (attempt + 1);
        while (Date.now() < until) { /* brief synchronous back-off */ }
      }
    }
    fs.writeFileSync(this.file, data);
    try { fs.unlinkSync(tmp); } catch { /* ignore */ }
  }
  async insertOne(doc) {
    const d = { _id: newId(), ...doc };
    this.docs[d._id] = d;
    this.flush();
    return d;
  }
  async findOne(filter) { return Object.values(this.docs).find((d) => matches(d, filter)) || null; }
  async find(filter, { sort, limit } = {}) {
    let out = Object.values(this.docs).filter((d) => matches(d, filter));
    if (sort) {
      const [k, dir] = Object.entries(sort)[0];
      out.sort((a, b) => (a[k] > b[k] ? 1 : a[k] < b[k] ? -1 : 0) * dir);
    }
    return limit ? out.slice(0, limit) : out;
  }
  // Update one matching document and return it as it was before, or null. Atomic: two simultaneous callers cannot both get it.
  async claimOne(filter, set) {
    const d = Object.values(this.docs).find((x) => matches(x, filter));
    if (!d) return null;
    const before = { ...d };
    Object.assign(d, set);
    this.flush();
    return before;
  }
  async updateOne(filter, set) {
    const d = await this.findOne(filter);
    if (!d) return null;
    Object.assign(d, set);
    this.flush();
    return d;
  }
  async deleteOne(filter) {
    const d = await this.findOne(filter);
    if (!d) return false;
    delete this.docs[d._id];
    this.flush();
    return true;
  }
  async deleteMany(filter) {
    const ids = Object.values(this.docs).filter((d) => matches(d, filter)).map((d) => d._id);
    ids.forEach((i) => delete this.docs[i]);
    if (ids.length) this.flush();
    return ids.length;
  }
}

class MongoCollection {
  constructor(col) { this.col = col; }
  async insertOne(doc) {
    const d = { _id: newId(), ...doc };
    await this.col.insertOne(d);
    return d;
  }
  findOne(filter) { return this.col.findOne(filter); }
  find(filter, { sort, limit } = {}) {
    let c = this.col.find(filter || {});
    if (sort) c = c.sort(sort);
    if (limit) c = c.limit(limit);
    return c.toArray();
  }
  claimOne(filter, set) { return this.col.findOneAndUpdate(filter, { $set: set }, { returnDocument: 'before' }); }
  async updateOne(filter, set) {
    await this.col.updateOne(filter, { $set: set });
    return this.col.findOne(filter);
  }
  async deleteOne(filter) { return (await this.col.deleteOne(filter)).deletedCount > 0; }
  async deleteMany(filter) { return (await this.col.deleteMany(filter)).deletedCount; }
}

const state = { backend: 'file', db: null, cols: {} };

async function connect() {
  try {
    const client = new MongoClient(env.mongoUri, { serverSelectionTimeoutMS: 1500 });
    await client.connect();
    await client.db('admin').command({ ping: 1 });
    state.db = client.db(env.mongoDb);
    state.backend = 'mongodb';
    await state.db.collection('users').createIndex({ email: 1 }, { unique: true });
    await state.db.collection('refresh_tokens').createIndex({ token_hash: 1 }, { unique: true });
    await state.db.collection('refresh_tokens').createIndex({ expires_at: 1 }, { expireAfterSeconds: 0 });
    await state.db.collection('invites').createIndex({ code_hash: 1 }, { unique: true });
    await state.db.collection('password_resets').createIndex({ code_hash: 1 }, { unique: true });
    await state.db.collection('watchlists').createIndex({ user_id: 1 });
    await state.db.collection('audit_log').createIndex({ user_id: 1, at: -1 });
  } catch (err) {
    fs.mkdirSync(env.dataDir, { recursive: true });
    console.warn(`[db] MongoDB unavailable (${err.name}); using JSON file store in ${env.dataDir}`);
  }
  return state.backend;
}

function collection(name) {
  if (!state.cols[name]) {
    state.cols[name] = state.backend === 'mongodb'
      ? new MongoCollection(state.db.collection(name))
      : new FileCollection(path.join(env.dataDir, `${name}.json`));
  }
  return state.cols[name];
}

module.exports = { connect, collection, backend: () => state.backend, newId };
