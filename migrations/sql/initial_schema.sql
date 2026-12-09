CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE TYPE user_role AS ENUM ('customer', 'owner', 'admin');
CREATE TYPE account_status AS ENUM ('active', 'suspended', 'deleted');
CREATE TYPE business_status AS ENUM ('pending', 'approved', 'rejected', 'suspended');
CREATE TYPE price_type AS ENUM ('fixed', 'starting', 'hourly', 'per_visit', 'per_unit', 'quote');
CREATE TYPE booking_status AS ENUM ('pending', 'accepted', 'rejected', 'cancelled', 'in_progress', 'completed');

CREATE TABLE users (
  id uuid PRIMARY KEY, email varchar(320) UNIQUE, role user_role NOT NULL DEFAULT 'customer',
  status account_status NOT NULL DEFAULT 'active', created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE user_profiles (
  id uuid PRIMARY KEY, user_id uuid NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
  full_name varchar(160), phone varchar(20), avatar_url varchar(1000), preferred_locality varchar(120),
  preferred_pincode varchar(6), created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE categories (
  id uuid PRIMARY KEY, parent_id uuid REFERENCES categories(id) ON DELETE RESTRICT,
  name varchar(100) NOT NULL, slug varchar(120) NOT NULL UNIQUE, description text, sort_order integer NOT NULL DEFAULT 0,
  is_active boolean NOT NULL DEFAULT true, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE subcategories (
  id uuid PRIMARY KEY, category_id uuid NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
  name varchar(100) NOT NULL, slug varchar(120) NOT NULL, sort_order integer NOT NULL DEFAULT 0,
  is_active boolean NOT NULL DEFAULT true, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_subcategory_category_slug UNIQUE(category_id, slug)
);
CREATE TABLE businesses (
  id uuid PRIMARY KEY, owner_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  name varchar(180) NOT NULL, slug varchar(200) NOT NULL UNIQUE, description text, phone varchar(20), email varchar(320),
  city varchar(100) NOT NULL DEFAULT 'Nagpur', locality varchar(120) NOT NULL, area varchar(120), pincode varchar(6) NOT NULL,
  address varchar(300), latitude numeric(9,6), longitude numeric(9,6),
  status business_status NOT NULL DEFAULT 'pending', verified_at timestamptz, is_deleted boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE business_documents (
  id uuid PRIMARY KEY, business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
  storage_path varchar(1000) NOT NULL, document_type varchar(60) NOT NULL, review_status varchar(20) NOT NULL DEFAULT 'pending',
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE services (
  id uuid PRIMARY KEY, business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
  category_id uuid NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
  subcategory_id uuid NOT NULL REFERENCES subcategories(id) ON DELETE RESTRICT,
  name varchar(180) NOT NULL, description text, price_type price_type NOT NULL, starting_price numeric(10,2),
  maximum_price numeric(10,2), currency varchar(3) NOT NULL DEFAULT 'INR', unit varchar(60), extra_charges jsonb,
  availability_text varchar(200), is_active boolean NOT NULL DEFAULT true, is_deleted boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ck_service_price_nonnegative CHECK(starting_price IS NULL OR starting_price >= 0)
);
CREATE TABLE service_images (
  id uuid PRIMARY KEY, service_id uuid NOT NULL REFERENCES services(id) ON DELETE CASCADE,
  storage_path varchar(1000) NOT NULL, image_url varchar(1200) NOT NULL, alt_text varchar(200),
  sort_order integer NOT NULL DEFAULT 0, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE service_pricing (
  id uuid PRIMARY KEY, service_id uuid NOT NULL REFERENCES services(id) ON DELETE CASCADE,
  label varchar(120) NOT NULL, price_type price_type NOT NULL, amount numeric(10,2), maximum_amount numeric(10,2),
  unit varchar(60), currency varchar(3) NOT NULL DEFAULT 'INR', is_active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ck_service_pricing_amount_nonnegative CHECK(amount IS NULL OR amount >= 0)
);
CREATE TABLE service_areas (
  id uuid PRIMARY KEY, business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
  city varchar(100) NOT NULL DEFAULT 'Nagpur', locality varchar(120) NOT NULL, area varchar(120), pincode varchar(6) NOT NULL,
  latitude numeric(9,6), longitude numeric(9,6), radius_km numeric(7,2),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE business_hours (
  id uuid PRIMARY KEY, business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
  weekday integer NOT NULL CHECK(weekday BETWEEN 0 AND 6), opens_at varchar(5), closes_at varchar(5),
  is_closed boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_business_hours_weekday UNIQUE(business_id, weekday)
);
CREATE TABLE bookings (
  id uuid PRIMARY KEY, customer_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE RESTRICT,
  service_id uuid NOT NULL REFERENCES services(id) ON DELETE RESTRICT, preferred_at timestamptz NOT NULL,
  status booking_status NOT NULL DEFAULT 'pending', customer_name varchar(160) NOT NULL, customer_phone varchar(20) NOT NULL,
  locality varchar(120) NOT NULL, pincode varchar(6) NOT NULL, private_address varchar(400), customer_note text,
  quoted_price numeric(10,2), created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE booking_status_history (
  id uuid PRIMARY KEY, booking_id uuid NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  changed_by uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT, old_status booking_status, new_status booking_status NOT NULL,
  note varchar(500), created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE enquiries (
  id uuid PRIMARY KEY, customer_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE RESTRICT,
  service_id uuid REFERENCES services(id) ON DELETE SET NULL, preferred_at timestamptz, status varchar(20) NOT NULL DEFAULT 'open',
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE enquiry_messages (
  id uuid PRIMARY KEY, enquiry_id uuid NOT NULL REFERENCES enquiries(id) ON DELETE CASCADE,
  sender_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT, body text NOT NULL, attachment_urls jsonb,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE reviews (
  id uuid PRIMARY KEY, booking_id uuid NOT NULL UNIQUE REFERENCES bookings(id) ON DELETE RESTRICT,
  customer_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE RESTRICT,
  service_id uuid NOT NULL REFERENCES services(id) ON DELETE RESTRICT, rating integer NOT NULL,
  comment text, owner_response text, is_hidden boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ck_review_rating_range CHECK(rating BETWEEN 1 AND 5)
);
CREATE TABLE wishlists (
  id uuid PRIMARY KEY, user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  service_id uuid NOT NULL REFERENCES services(id) ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_wishlist_user_service UNIQUE(user_id, service_id)
);
CREATE TABLE notifications (
  id uuid PRIMARY KEY, user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE, kind varchar(60) NOT NULL,
  title varchar(180) NOT NULL, body varchar(500) NOT NULL, payload jsonb, read_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE conversations (
  id uuid PRIMARY KEY, customer_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  business_id uuid NOT NULL REFERENCES businesses(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_conversation_customer_business UNIQUE(customer_id, business_id)
);
CREATE TABLE messages (
  id uuid PRIMARY KEY, conversation_id uuid NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  sender_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT, body text NOT NULL, attachment_urls jsonb,
  read_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE reports (
  id uuid PRIMARY KEY, reporter_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  target_type varchar(30) NOT NULL, target_id uuid NOT NULL, reason varchar(100) NOT NULL, details text,
  status varchar(20) NOT NULL DEFAULT 'open', created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE admin_actions (
  id uuid PRIMARY KEY, admin_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  action varchar(80) NOT NULL, target_type varchar(40) NOT NULL, target_id uuid NOT NULL, details jsonb,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ix_users_email ON users(email);
CREATE INDEX ix_users_created_at ON users(created_at);
CREATE INDEX ix_user_profiles_phone ON user_profiles(phone);
CREATE INDEX ix_user_profiles_preferred_locality ON user_profiles(preferred_locality);
CREATE INDEX ix_user_profiles_preferred_pincode ON user_profiles(preferred_pincode);
CREATE INDEX ix_user_profiles_created_at ON user_profiles(created_at);
CREATE INDEX ix_categories_parent_id ON categories(parent_id);
CREATE INDEX ix_categories_is_active ON categories(is_active);
CREATE INDEX ix_categories_created_at ON categories(created_at);
CREATE INDEX ix_subcategories_category_id ON subcategories(category_id);
CREATE INDEX ix_subcategories_is_active ON subcategories(is_active);
CREATE INDEX ix_subcategories_created_at ON subcategories(created_at);
CREATE INDEX ix_businesses_owner_id ON businesses(owner_id);
CREATE INDEX ix_businesses_slug ON businesses(slug);
CREATE INDEX ix_businesses_city ON businesses(city);
CREATE INDEX ix_businesses_locality ON businesses(locality);
CREATE INDEX ix_businesses_pincode ON businesses(pincode);
CREATE INDEX ix_businesses_status ON businesses(status);
CREATE INDEX ix_businesses_is_deleted ON businesses(is_deleted);
CREATE INDEX ix_businesses_created_at ON businesses(created_at);
CREATE INDEX ix_businesses_search_name_trgm ON businesses USING gin(name gin_trgm_ops);
CREATE INDEX ix_businesses_city_locality_pin ON businesses(city, locality, pincode);
CREATE INDEX ix_business_documents_business_id ON business_documents(business_id);
CREATE INDEX ix_business_documents_created_at ON business_documents(created_at);
CREATE INDEX ix_services_business_id ON services(business_id);
CREATE INDEX ix_services_category_id ON services(category_id);
CREATE INDEX ix_services_subcategory_id ON services(subcategory_id);
CREATE INDEX ix_services_is_active ON services(is_active);
CREATE INDEX ix_services_created_at ON services(created_at);
CREATE INDEX ix_services_category_active ON services(category_id, is_active);
CREATE INDEX ix_services_search_text ON services USING gin(to_tsvector('simple', coalesce(name, '') || ' ' || coalesce(description, '')));
CREATE INDEX ix_services_search_name_trgm ON services USING gin(name gin_trgm_ops);
CREATE INDEX ix_service_images_service_id ON service_images(service_id);
CREATE INDEX ix_service_images_created_at ON service_images(created_at);
CREATE INDEX ix_service_pricing_service_id ON service_pricing(service_id);
CREATE INDEX ix_service_pricing_created_at ON service_pricing(created_at);
CREATE INDEX ix_service_areas_business_id ON service_areas(business_id);
CREATE INDEX ix_service_areas_locality ON service_areas(locality);
CREATE INDEX ix_service_areas_pincode ON service_areas(pincode);
CREATE INDEX ix_service_areas_created_at ON service_areas(created_at);
CREATE INDEX ix_service_areas_locality_pin ON service_areas(locality, pincode);
CREATE INDEX ix_business_hours_business_id ON business_hours(business_id);
CREATE INDEX ix_business_hours_created_at ON business_hours(created_at);
CREATE INDEX ix_bookings_customer_id ON bookings(customer_id);
CREATE INDEX ix_bookings_business_id ON bookings(business_id);
CREATE INDEX ix_bookings_service_id ON bookings(service_id);
CREATE INDEX ix_bookings_status ON bookings(status);
CREATE INDEX ix_bookings_created_at ON bookings(created_at);
CREATE INDEX ix_bookings_customer_status ON bookings(customer_id, status);
CREATE INDEX ix_bookings_business_status ON bookings(business_id, status);
CREATE INDEX ix_booking_status_history_booking_id ON booking_status_history(booking_id);
CREATE INDEX ix_booking_status_history_changed_by ON booking_status_history(changed_by);
CREATE INDEX ix_booking_status_history_created_at ON booking_status_history(created_at);
CREATE INDEX ix_enquiries_customer_id ON enquiries(customer_id);
CREATE INDEX ix_enquiries_business_id ON enquiries(business_id);
CREATE INDEX ix_enquiries_service_id ON enquiries(service_id);
CREATE INDEX ix_enquiries_status ON enquiries(status);
CREATE INDEX ix_enquiries_created_at ON enquiries(created_at);
CREATE INDEX ix_enquiry_messages_enquiry_id ON enquiry_messages(enquiry_id);
CREATE INDEX ix_enquiry_messages_sender_id ON enquiry_messages(sender_id);
CREATE INDEX ix_enquiry_messages_created_at ON enquiry_messages(created_at);
CREATE INDEX ix_reviews_booking_id ON reviews(booking_id);
CREATE INDEX ix_reviews_customer_id ON reviews(customer_id);
CREATE INDEX ix_reviews_business_id ON reviews(business_id);
CREATE INDEX ix_reviews_service_id ON reviews(service_id);
CREATE INDEX ix_reviews_created_at ON reviews(created_at);
CREATE INDEX ix_wishlists_user_id ON wishlists(user_id);
CREATE INDEX ix_wishlists_service_id ON wishlists(service_id);
CREATE INDEX ix_wishlists_created_at ON wishlists(created_at);
CREATE INDEX ix_notifications_user_id ON notifications(user_id);
CREATE INDEX ix_notifications_created_at ON notifications(created_at);
CREATE INDEX ix_conversations_customer_id ON conversations(customer_id);
CREATE INDEX ix_conversations_business_id ON conversations(business_id);
CREATE INDEX ix_conversations_created_at ON conversations(created_at);
CREATE INDEX ix_messages_conversation_id ON messages(conversation_id);
CREATE INDEX ix_messages_sender_id ON messages(sender_id);
CREATE INDEX ix_messages_created_at ON messages(created_at);
CREATE INDEX ix_reports_reporter_id ON reports(reporter_id);
CREATE INDEX ix_reports_target_id ON reports(target_id);
CREATE INDEX ix_reports_status ON reports(status);
CREATE INDEX ix_reports_created_at ON reports(created_at);
CREATE INDEX ix_admin_actions_admin_id ON admin_actions(admin_id);
CREATE INDEX ix_admin_actions_target_id ON admin_actions(target_id);
CREATE INDEX ix_admin_actions_created_at ON admin_actions(created_at);

ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE businesses ENABLE ROW LEVEL SECURITY;
ALTER TABLE business_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE categories ENABLE ROW LEVEL SECURITY;
ALTER TABLE subcategories ENABLE ROW LEVEL SECURITY;
ALTER TABLE services ENABLE ROW LEVEL SECURITY;
ALTER TABLE service_images ENABLE ROW LEVEL SECURITY;
ALTER TABLE service_pricing ENABLE ROW LEVEL SECURITY;
ALTER TABLE service_areas ENABLE ROW LEVEL SECURITY;
ALTER TABLE business_hours ENABLE ROW LEVEL SECURITY;
ALTER TABLE bookings ENABLE ROW LEVEL SECURITY;
ALTER TABLE booking_status_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE enquiries ENABLE ROW LEVEL SECURITY;
ALTER TABLE enquiry_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE wishlists ENABLE ROW LEVEL SECURITY;
ALTER TABLE notifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE reports ENABLE ROW LEVEL SECURITY;
ALTER TABLE admin_actions ENABLE ROW LEVEL SECURITY;
