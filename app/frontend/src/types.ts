export type Board = 'commander' | 'main' | 'maybe';

export interface Face {
  name: string;
  mana_cost: string;
  type_line: string;
  oracle_text: string;
  power: string | null;
  toughness: string | null;
  loyalty: string | null;
  defense: string | null;
  colors: string;
}

export interface Lgs {
  price: number;
  store: string;
  url: string;
  checked: string;
  file: string;
}

export interface Card {
  id: string;
  oracle_id: string;
  name: string;
  layout: string;
  mana_cost: string;
  cmc: number;
  type_line: string;
  oracle_text: string;
  power: string | null;
  toughness: string | null;
  loyalty: string | null;
  defense: string | null;
  colors: string;
  color_identity: string;
  produced_mana: string;
  keywords: string[];
  legal_commander: string;
  game_changer: boolean;
  edhrec_rank: number | null;
  rarity: string;
  set: string;
  set_name: string;
  collector_number: string;
  released_at: string;
  artist: string;
  prices: { usd: number | null; usd_foil: number | null; eur: number | null };
  scryfall_uri: string;
  faces: Face[];
  image_faces: number;
  has_image: boolean;
  roles: string[];
  lgs?: Lgs | null;
}

export interface Entry {
  id: number;
  card_id: string;
  oracle_id: string;
  name: string;
  qty: number;
  board: Board;
  category: string;
  card: Card | null;
}

export interface Deck {
  id: number;
  name: string;
  description: string;
  format: string;
  created_at: string;
  updated_at: string;
  entries: Entry[];
}

export interface DeckSummary {
  id: number;
  name: string;
  description: string;
  updated_at: string;
  card_count: number;
  commanders: { id: string; name: string }[];
  color_identity: string;
  cover_id: string | null;
  price_usd: number;
}

export interface SymbolInfo {
  url: string;
  english: string;
  colors: string;
}

export interface Status {
  db_path: string;
  cards: number;
  printings: number;
  bulk_updated_at: string | null;
  roles_updated_at: string | null;
  role_tags: number;
  symbols: number;
  images: number;
  images_mb: number;
  lgs_prices: number;
  sync: { running: boolean; error: string | null; log: string[] };
}

export interface SearchResult {
  cards: Card[];
  total: number;
  source: string;
}
