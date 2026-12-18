// Create a local user without the web form:  npm run seed:user -- <email> <password> [name]
const bcrypt = require('bcryptjs');
const db = require('../src/config/db');

(async () => {
  const [email, password, name] = process.argv.slice(2);
  if (!email || !password || password.length < 10) {
    console.error('usage: npm run seed:user -- <email> <password(>=10 chars)> [name]');
    process.exit(1);
  }
  await db.connect();
  const users = db.collection('users');
  if (await users.findOne({ email: email.toLowerCase() })) { console.log('user exists'); process.exit(0); }
  await users.insertOne({ email: email.toLowerCase(), name: name || email.split('@')[0],
    password_hash: await bcrypt.hash(password, 12), created_at: new Date().toISOString() });
  console.log(`created ${email}`);
  process.exit(0);
})();
