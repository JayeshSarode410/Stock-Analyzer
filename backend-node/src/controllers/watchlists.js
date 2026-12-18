const { collection } = require('../config/db');
const { ApiError } = require('../middleware');

const TICKER = /^[A-Za-z0-9:&.\-]{1,30}$/;
const clean = (list) => [...new Set((list || []).map((t) => String(t).trim().toUpperCase()).filter((t) => TICKER.test(t)))].slice(0, 100);

exports.list = async (req, res) => {
  res.json({ watchlists: await collection('watchlists').find({ user_id: req.user.id }, { sort: { created_at: -1 } }) });
};

exports.create = async (req, res) => {
  const doc = await collection('watchlists').insertOne({
    user_id: req.user.id, name: req.body.name.slice(0, 80), tickers: clean(req.body.tickers),
    tags: (req.body.tags || []).slice(0, 10).map((x) => String(x).slice(0, 30)), created_at: new Date().toISOString(),
  });
  res.status(201).json(doc);
};

exports.update = async (req, res) => {
  const col = collection('watchlists');
  const wl = await col.findOne({ _id: req.params.id, user_id: req.user.id });
  if (!wl) throw new ApiError(404, 'not_found', 'Watchlist not found');
  const set = { updated_at: new Date().toISOString() };
  if (req.body.name) set.name = String(req.body.name).slice(0, 80);
  if (req.body.tickers) set.tickers = clean(req.body.tickers);
  if (req.body.tags) set.tags = req.body.tags.slice(0, 10);
  res.json(await col.updateOne({ _id: wl._id, user_id: req.user.id }, set));
};

exports.remove = async (req, res) => {
  const ok = await collection('watchlists').deleteOne({ _id: req.params.id, user_id: req.user.id });
  if (!ok) throw new ApiError(404, 'not_found', 'Watchlist not found');
  res.json({ deleted: req.params.id });
};
