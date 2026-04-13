import streamlit as st
import requests
import pandas as pd
from datetime import datetime, timedelta
import json
import time
import hashlib
import re
import os
import base64
import sqlite3
from contextlib import contextmanager

try:
    from bs4 import BeautifulSoup
    BS4_AVAILABLE = True
except ImportError:
    try:
        import html.parser
        from html.parser import HTMLParser
        BS4_AVAILABLE = False
    except ImportError:
        BS4_AVAILABLE = False

# Türkçe karakter deste için ayarlar
import locale
try:
    locale.setlocale(locale.LC_ALL, 'tr_TR.UTF-8')
except:
    try:
        locale.setlocale(locale.LC_ALL, 'Turkish')
    except:
        pass

# SQLite Veritaban Ayarlar
DATABASE_NAME = "fiyattakip.db"

@contextmanager
def get_db_connection():
    """SQLite veritaban balants context manager"""
    conn = sqlite3.connect(DATABASE_NAME)
    conn.row_factory = sqlite3.Row  # Dictionary gibi eriim
    try:
        yield conn
    finally:
        conn.close()

def init_database():
    """Veritaban tablolar olutur"""
    try:
        with get_db_connection() as conn:
            # Kullanici tablosu
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_active TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            # rn tablosu
            conn.execute("""
                CREATE TABLE IF NOT EXISTS products (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    url TEXT NOT NULL,
                    site TEXT NOT NULL,
                    current_price REAL NOT NULL DEFAULT 0,
                    target_price REAL DEFAULT 0,
                    initial_price REAL NOT NULL DEFAULT 0,
                    change_amount REAL DEFAULT 0,
                    change_percent REAL DEFAULT 0,
                    days_tracked INTEGER DEFAULT 0,
                    last_checked TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    added_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    notify_drop INTEGER DEFAULT 1,
                    notify_target INTEGER DEFAULT 1,
                    notify_all INTEGER DEFAULT 0,
                    phone_notify INTEGER DEFAULT 1,
                    is_manual INTEGER DEFAULT 0,
                    FOREIGN KEY (user_id) REFERENCES users (id)
                )
            """)
            
            # Fiyat gemi tablosu
            conn.execute("""
                CREATE TABLE IF NOT EXISTS price_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id INTEGER NOT NULL,
                    price REAL NOT NULL,
                    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (product_id) REFERENCES products (id)
                )
            """)
            
            conn.commit()
    except Exception as e:
        st.error(f"Veritaban hatasi: {str(e)}")

# Veritaban CRUD Fonksiyonlar
def get_or_create_user(user_id):
    """Kullanici varsa getir, yoksa olustur"""
    try:
        with get_db_connection() as conn:
            cursor = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,))
            user = cursor.fetchone()
            
            if not user:
                conn.execute("INSERT INTO users (id) VALUES (?)", (user_id,))
                conn.commit()
                user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            else:
                # Son aktivite gncelle
                conn.execute("UPDATE users SET last_active = CURRENT_TIMESTAMP WHERE id = ?", (user_id,))
                conn.commit()
            
            return dict(user)
    except Exception as e:
        return {"id": user_id, "created_at": datetime.now(), "last_active": datetime.now()}

def get_user_products(user_id):
    """Kullanici rnlerini getir"""
    try:
        with get_db_connection() as conn:
            cursor = conn.execute("""
                SELECT * FROM products 
                WHERE user_id = ? 
                ORDER BY added_date DESC
            """, (user_id,))
            products = []
            for row in cursor.fetchall():
                product = dict(row)
                # Veri tiplerini dzelt
                product['current_price'] = float(product['current_price']) if product['current_price'] else 0.0
                product['target_price'] = float(product['target_price']) if product['target_price'] else 0.0
                product['initial_price'] = float(product['initial_price']) if product['initial_price'] else 0.0
                product['change_amount'] = float(product['change_amount']) if product['change_amount'] else 0.0
                product['change_percent'] = float(product['change_percent']) if product['change_percent'] else 0.0
                product['days_tracked'] = int(product['days_tracked']) if product['days_tracked'] else 0
                product['notify_drop'] = bool(product['notify_drop'])
                product['notify_target'] = bool(product['notify_target'])
                product['notify_all'] = bool(product['notify_all'])
                product['phone_notify'] = bool(product['phone_notify'])
                product['is_manual'] = bool(product['is_manual'])
                products.append(product)
            return products
    except Exception as e:
        return []

def add_product(product_data):
    """Yeni rn ekle"""
    try:
        with get_db_connection() as conn:
            cursor = conn.execute("""
                INSERT INTO products (
                    user_id, name, url, site, current_price, target_price, 
                    initial_price, notify_drop, notify_target, notify_all, 
                    phone_notify, is_manual
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                product_data['user_id'],
                product_data['name'],
                product_data['url'],
                product_data['site'],
                float(product_data['current_price']),
                float(product_data['target_price']),
                float(product_data['initial_price']),
                int(product_data['notify_drop']),
                int(product_data['notify_target']),
                int(product_data['notify_all']),
                int(product_data['phone_notify']),
                int(product_data['is_manual'])
            ))
            
            product_id = cursor.lastrowid
            
            # lk fiyat kaydini ekle
            conn.execute("""
                INSERT INTO price_history (product_id, price) VALUES (?, ?)
            """, (product_id, float(product_data['current_price'])))
            
            conn.commit()
            return product_id
    except Exception as e:
        return None

def update_product(product_id, update_data):
    """rn bilgilerini gncelle"""
    try:
        with get_db_connection() as conn:
            # Gncelleme sorgusu olutur
            set_clauses = []
            values = []
            
            for key, value in update_data.items():
                if key != 'id' and key != 'user_id':
                    set_clauses.append(f"{key} = ?")
                    values.append(value)
            
            if set_clauses:
                values.append(product_id)
                conn.execute(f"""
                    UPDATE products 
                    SET {', '.join(set_clauses)}
                    WHERE id = ?
                """, values)
                
                # Fiyat deitiyse gemiye ekle
                if 'current_price' in update_data:
                    conn.execute("""
                        INSERT INTO price_history (product_id, price) VALUES (?, ?)
                    """, (product_id, float(update_data['current_price'])))
                
                conn.commit()
                return True
    except Exception as e:
        return False

def delete_product(product_id, user_id):
    """rn sil"""
    try:
        with get_db_connection() as conn:
            # nce fiyat gemini sil
            conn.execute("DELETE FROM price_history WHERE product_id = ?", (product_id,))
            # Sonra rnü sil
            conn.execute("DELETE FROM products WHERE id = ? AND user_id = ?", (product_id, user_id))
            conn.commit()
            return True
    except Exception as e:
        return False

# Fiyat ekme fonksiyonlar
def scrape_trendyol_price(url):
    """Trendyol'dan rn bilgilerini ek"""
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        
        response = requests.get(url, headers=headers, timeout=10)
        content = response.text
        
        price = None
        name = "Trendyol rn"
        
        if BS4_AVAILABLE:
            soup = BeautifulSoup(content, 'html.parser')
            
            # Trendyol fiyat ekme
            price_selectors = [
                {'tag': 'span', 'class': 'prc-dsc'},
                {'tag': 'span', 'class': 'prc-slg'},
                {'tag': 'div', 'class': 'prc-box'},
                {'tag': 'span', 'class': 'price'},
                {'tag': 'span', 'data-test': 'price-current-price'}
            ]
            
            for selector in price_selectors:
                price_element = soup.find(selector['tag'], class_=selector.get('class'))
                if not price_element and selector.get('data-test'):
                    price_element = soup.find(selector['tag'], attrs={'data-test': selector['data-test']})
                
                if price_element:
                    price_text = price_element.get_text().strip()
                    price_clean = re.sub(r'[^\d.,]', '', price_text)
                    price_match = re.search(r'([\d.,]+)', price_clean)
                    if price_match:
                        try:
                            price = float(price_match.group(1).replace('.', '').replace(',', '.'))
                            break
                        except:
                            continue
            
            # Trendyol rn ad ekme
            name_selectors = [
                {'tag': 'h1', 'class': 'pr-new-br'},
                {'tag': 'h1', 'class': 'product-name'},
                {'tag': 'h1'}
            ]
            
            for selector in name_selectors:
                name_element = soup.find(selector['tag'], class_=selector.get('class'))
                if not name_element:
                    name_element = soup.find(selector['tag'])
                
                if name_element:
                    name = name_element.get_text().strip()
                    break
        
        else:
            # Regex ile fiyat ekme
            price_patterns = [
                r'"price"\s*:\s*([\d.]+)',
                r'"currentPrice"\s*:\s*([\d.]+)',
                r'"salePrice"\s*:\s*([\d.]+)',
                r'(\d+,\d{2})\s*TL'
            ]
            
            for pattern in price_patterns:
                matches = re.findall(pattern, content)
                if matches:
                    try:
                        price = float(matches[0].replace(',', '.'))
                        break
                    except:
                        continue
            
            # Balik ekme
            title_match = re.search(r'<title[^>]*>([^<]+)</title>', content, re.IGNORECASE)
            if title_match:
                name = title_match.group(1).strip()
        
        return {
            'price': price,
            'name': name,
            'success': price is not None
        }
        
    except Exception as e:
        return {
            'price': None,
            'name': None,
            'success': False,
            'error': str(e)
        }

def scrape_amazon_price(url):
    """Amazon'dan rn bilgilerini ek"""
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
            'Accept-Language': 'tr-TR,tr;q=0.9,en;q=0.8'
        }
        
        response = requests.get(url, headers=headers, timeout=10)
        content = response.text
        
        price = None
        name = "Amazon rn"
        
        if BS4_AVAILABLE:
            soup = BeautifulSoup(content, 'html.parser')
            
            # Amazon fiyat ekme
            price_selectors = [
                {'tag': 'span', 'class': 'a-price-whole'},
                {'tag': 'span', 'class': 'a-price-fraction'},
                {'tag': 'span', 'class': 'a-offscreen'}
            ]
            
            for selector in price_selectors:
                price_element = soup.find(selector['tag'], class_=selector.get('class'))
                if price_element:
                    price_text = price_element.get_text().strip()
                    price_clean = re.sub(r'[^\d.,]', '', price_text)
                    price_match = re.search(r'([\d.,]+)', price_clean)
                    if price_match:
                        try:
                            price = float(price_match.group(1).replace(',', '.'))
                            break
                        except:
                            continue
            
            # Amazon rn ad ekme
            name_selectors = [
                {'tag': 'span', 'id': 'productTitle'},
                {'tag': 'h1', 'id': 'title'},
                {'tag': 'h1'}
            ]
            
            for selector in name_selectors:
                name_element = soup.find(selector['tag'], id=selector.get('id'))
                if not name_element:
                    name_element = soup.find(selector['tag'])
                
                if name_element:
                    name = name_element.get_text().strip()
                    break
        
        else:
            # Regex ile fiyat ekme
            price_patterns = [
                r'"price"\s*:\s*([\d.]+)',
                r'"currentPrice"\s*:\s*([\d.]+)',
                r'(\d+,\d{2})\s*TL'
            ]
            
            for pattern in price_patterns:
                matches = re.findall(pattern, content)
                if matches:
                    try:
                        price = float(matches[0].replace(',', '.'))
                        break
                    except:
                        continue
            
            # Balik ekme
            title_match = re.search(r'<title[^>]*>([^<]+)</title>', content, re.IGNORECASE)
            if title_match:
                name = title_match.group(1).strip()
        
        return {
            'price': price,
            'name': name,
            'success': price is not None
        }
        
    except Exception as e:
        return {
            'price': None,
            'name': None,
            'success': False,
            'error': str(e)
        }

def scrape_hepsiburada_price(url):
    """Hepsiburada'dan rn bilgilerini ek"""
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        
        response = requests.get(url, headers=headers, timeout=10)
        content = response.text
        
        price = None
        name = "Hepsiburada rn"
        
        if BS4_AVAILABLE:
            soup = BeautifulSoup(content, 'html.parser')
            
            # Fiyat ekme
            price_element = soup.find('span', {'data-bind': 'text: price'})
            if not price_element:
                price_element = soup.find('span', class_='price')
            
            if price_element:
                price_text = price_element.get_text().strip()
                price_match = re.search(r'([\d.]+)', price_text.replace('.', '').replace(',', '.'))
                if price_match:
                    price = float(price_match.group(1))
            
            # rn ad ekme
            name_element = soup.find('h1', class_='product-name')
            if not name_element:
                name_element = soup.find('h1')
            
            if name_element:
                name = name_element.get_text().strip()
        
        else:
            # Regex ile fiyat ekme
            price_patterns = [
                r'"price"\s*:\s*([\d.]+)',
                r'"currentPrice"\s*:\s*([\d.]+)',
                r'(\d+,\d{2})\s*TL'
            ]
            
            for pattern in price_patterns:
                matches = re.findall(pattern, content)
                if matches:
                    try:
                        price = float(matches[0].replace(',', '.'))
                        break
                    except:
                        continue
            
            # Balik ekme
            title_match = re.search(r'<title[^>]*>([^<]+)</title>', content, re.IGNORECASE)
            if title_match:
                name = title_match.group(1).strip()
        
        return {
            'price': price,
            'name': name,
            'success': price is not None
        }
        
    except Exception as e:
        return {
            'price': None,
            'name': None,
            'success': False,
            'error': str(e)
        }

def scrape_n11_price(url):
    """N11'den rn bilgilerini ek"""
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        
        response = requests.get(url, headers=headers, timeout=10)
        content = response.text
        
        price = None
        name = "N11 rn"
        
        if BS4_AVAILABLE:
            soup = BeautifulSoup(content, 'html.parser')
            
            # N11 fiyat ekme
            price_selectors = [
                {'tag': 'span', 'class': 'price'},
                {'tag': 'span', 'class': 'newPrice'}
            ]
            
            for selector in price_selectors:
                price_element = soup.find(selector['tag'], class_=selector.get('class'))
                if price_element:
                    price_text = price_element.get_text().strip()
                    price_clean = re.sub(r'[^\d.,]', '', price_text)
                    price_match = re.search(r'([\d.,]+)', price_clean)
                    if price_match:
                        try:
                            price = float(price_match.group(1).replace(',', '.'))
                            break
                        except:
                            continue
            
            # N11 rn ad ekme
            name_selectors = [
                {'tag': 'h1', 'class': 'productName'},
                {'tag': 'h1'}
            ]
            
            for selector in name_selectors:
                name_element = soup.find(selector['tag'], class_=selector.get('class'))
                if not name_element:
                    name_element = soup.find(selector['tag'])
                
                if name_element:
                    name = name_element.get_text().strip()
                    break
        
        else:
            # Regex ile fiyat ekme
            price_patterns = [
                r'"price"\s*:\s*([\d.]+)',
                r'"currentPrice"\s*:\s*([\d.]+)',
                r'(\d+,\d{2})\s*TL'
            ]
            
            for pattern in price_patterns:
                matches = re.findall(pattern, content)
                if matches:
                    try:
                        price = float(matches[0].replace(',', '.'))
                        break
                    except:
                        continue
            
            # Balik ekme
            title_match = re.search(r'<title[^>]*>([^<]+)</title>', content, re.IGNORECASE)
            if title_match:
                name = title_match.group(1).strip()
        
        return {
            'price': price,
            'name': name,
            'success': price is not None
        }
        
    except Exception as e:
        return {
            'price': None,
            'name': None,
            'success': False,
            'error': str(e)
        }

def scrape_price(url, site):
    """Site'e göre uygun fiyat ekme fonksiyonunu çagir"""
    if site == "Trendyol":
        return scrape_trendyol_price(url)
    elif site == "Amazon":
        return scrape_amazon_price(url)
    elif site == "Hepsiburada":
        return scrape_hepsiburada_price(url)
    elif site == "N11":
        return scrape_n11_price(url)
    else:
        return {
            'price': None,
            'name': f"Bilinmeyen Site rn",
            'success': False,
            'error': 'Desteklenmeyen site'
        }

# Mobil uyumlu ayarlar
st.set_page_config(
    page_title="Fiyat Takip",
    page_icon="",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Veritaban olutur
if 'db_initialized' not in st.session_state:
    init_database()
    st.session_state.db_initialized = True

# Mobil uyumlu CSS
st.markdown("""
<meta charset="UTF-8">
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap');
    
    * {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    }
    
    body {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        -webkit-font-smoothing: antialiased;
        -moz-osx-font-smoothing: grayscale;
    }
    
    .main-header {
        text-align: center;
        margin-bottom: 30px;
        padding: 20px;
        background: linear-gradient(135deg, #f8fafc 0%, #f1f5f9 100%);
        border-radius: 15px;
        box-shadow: 0 4px 6px rgba(0,0,0,0.1);
    }
    
    .product-card {
        background: white;
        padding: 20px;
        border-radius: 12px;
        border: 1px solid #e2e8f0;
        margin-bottom: 15px;
        box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        transition: transform 0.2s;
    }
    
    .product-card:hover {
        transform: translateY(-2px);
        box-shadow: 0 4px 8px rgba(0,0,0,0.15);
    }
    
    .price-current {
        font-size: 1.8rem;
        font-weight: 800;
        color: #16a34a;
    }
    
    .price-label {
        font-size: 0.75rem;
        color: #64748b;
        margin-bottom: 4px;
        font-weight: 600;
    }
    
    .price-change-up {
        color: #dc2626;
        font-weight: 700;
        background: #fee2e2;
        padding: 4px 8px;
        border-radius: 6px;
        display: inline-block;
    }
    
    .price-change-down {
        color: #16a34a;
        font-weight: 700;
        background: #dcfce7;
        padding: 4px 8px;
        border-radius: 6px;
        display: inline-block;
    }
    
    .badge {
        padding: 4px 12px;
        border-radius: 20px;
        font-size: 0.75rem;
        font-weight: 700;
        color: white;
        margin-right: 5px;
        margin-bottom: 5px;
        display: inline-block;
    }
    
    .badge-site { background: #4f46e5; }
    .badge-manual { background: #ea580c; }
    .badge-target { background: #ea580c; }
    .badge-success { background: #16a34a; }
    
    .user-info {
        background: #f8fafc;
        padding: 15px;
        border-radius: 10px;
        border: 1px solid #e2e8f0;
        margin-bottom: 20px;
    }
    
    .section-title {
        font-size: 1.2rem;
        font-weight: 700;
        color: #1e293b;
        margin-bottom: 15px;
        padding-bottom: 10px;
        border-bottom: 2px solid #e2e8f0;
    }
    
    .product-name {
        font-size: 1.1rem;
        font-weight: 700;
        color: #1e293b;
        margin-bottom: 10px;
        line-height: 1.4;
    }
    
    .btn-add {
        background: linear-gradient(135deg, #4f46e5 0%, #6366f1 100%);
        color: white;
        border: none;
        padding: 12px 24px;
        border-radius: 8px;
        font-weight: 700;
        cursor: pointer;
        transition: all 0.3s;
        width: 100%;
        font-size: 1rem;
    }
    
    .btn-add:hover {
        transform: translateY(-2px);
        box-shadow: 0 4px 12px rgba(79, 70, 229, 0.3);
    }
    
    .btn {
        background: #4f46e5;
        color: white;
        border: none;
        padding: 8px 16px;
        border-radius: 6px;
        font-weight: 600;
        cursor: pointer;
        font-size: 0.85rem;
        margin-right: 5px;
    }
    
    .btn:hover {
        background: #4338ca;
    }
    
    /* Mobil uyumlu stiller */
    @media (max-width: 768px) {
        .main-header {
            padding: 15px;
            margin-bottom: 20px;
        }
        
        .product-card {
            padding: 15px;
            margin-bottom: 10px;
        }
        
        .price-current {
            font-size: 1.5rem;
        }
        
        .section-title {
            font-size: 1.1rem;
        }
        
        .product-name {
            font-size: 1rem;
        }
    }
    
    @media (max-width: 480px) {
        .main-header {
            padding: 10px;
            margin-bottom: 15px;
        }
        
        .product-card {
            padding: 10px;
            margin-bottom: 8px;
        }
        
        .price-current {
            font-size: 1.3rem;
        }
        
        .section-title {
            font-size: 1rem;
        }
        
        .product-name {
            font-size: 0.9rem;
        }
        
        .btn-add {
            padding: 10px 20px;
            font-size: 0.9rem;
        }
    }
</style>
""", unsafe_allow_html=True)

# Kullanici sistemi
def get_persistent_user_id():
    """Kalici kullanici ID'si olustur"""
    if 'persistent_user_id' not in st.session_state:
        # nce URL parametresini kontrol et
        query_params = st.query_params
        if 'user' in query_params:
            user_id = query_params['user']
        else:
            # Browser bilgilerinden benzersiz ID olustur
            user_agent = st.context.headers.get('user-agent', '')
            ip_info = st.context.headers.get('x-forwarded-for', 'localhost')
            unique_string = f"{user_agent}_{ip_info}_{datetime.now().strftime('%Y-%m-%d')}"
            user_id = hashlib.md5(unique_string.encode()).hexdigest()[:12]
        
        st.session_state.persistent_user_id = user_id
        get_or_create_user(user_id)
    
    return st.session_state.persistent_user_id

def get_user_data():
    """Kullanici verilerini SQLite'dan getir"""
    user_id = get_persistent_user_id()
    return get_user_products(user_id)

# Ana uygulama
user_id = get_persistent_user_id()

# Header
st.markdown(f"""
<div class="main-header">
    <h1>Fiyat Takip</h1>
    <p>Tm alisveris sitelerinden akll fiyat takibi</p>
    <div class="user-info">
        <strong>Kullanici Kodu:</strong> {user_id[:4]}-{user_id[4:8]}-{user_id[8:]}
        <br>
        <small>Veriler kalici olarak saklanir. Mobil uyumlu.</small>
    </div>
</div>
""", unsafe_allow_html=True)

# Sidebar
with st.sidebar:
    st.header("Kullanici lemleri")
    
    # Kullanici kodu girme
    st.subheader("Baska Cihaza Baglan")
    connect_code = st.text_input("Kullanici Kodu", placeholder="XXXX-XXXX-XXXX")
    
    if connect_code and st.button("Baglan"):
        clean_code = connect_code.replace("-", "")
        if len(clean_code) == 12:
            st.session_state.persistent_user_id = clean_code
            get_or_create_user(clean_code)
            st.success("Baska kullaniciya baglandiniz!")
            st.rerun()
        else:
            st.error("Gecersiz kod!")
    
    if st.button("Yeni Kullanici Olustur"):
        if 'persistent_user_id' in st.session_state:
            del st.session_state.persistent_user_id
        st.rerun()
    
    st.markdown("---")
    st.header("Istatistikler")
    products = get_user_data()
    
    if products:
        col1, col2 = st.columns(2)
        with col1:
            st.metric("Toplam rn", len(products))
            avg_price = sum(p['current_price'] for p in products) / len(products)
            st.metric("Ortalama Fiyat", f"{avg_price:.2f} TL")
        with col2:
            with_target = [p for p in products if p['target_price'] > 0]
            st.metric("Hedef Belirtilen", len(with_target))
            
            with_change = [p for p in products if p['change_amount'] != 0]
            st.metric("Fiyat deiimi", len(with_change))

# Ana ierik
products = get_user_data()

# Yeni rn ekleme formu
st.markdown('<div class="section-title">Yeni rn Ekle</div>', unsafe_allow_html=True)

col1, col2 = st.columns([2, 1])

with col1:
    url = st.text_input("rn Linki", placeholder="Trendyol, Amazon, Hepsiburada, N11...")

with col2:
    target_price = st.number_input("Hedef Fiyat (TL)", min_value=0.0, step=0.01, format="%.2f")

# Manuel fiyat kontrol
is_hepsiburada = url and "hepsiburada.com" in url.lower()
is_manual_price = st.checkbox("Manuel Fiyat Girii", value=is_hepsiburada, help="Hepsiburada iin otomatik fiyat ekme")

manual_price = None
if is_manual_price:
    manual_price = st.number_input("Manuel Fiyat (TL)", min_value=0.0, step=0.01, format="%.2f")

# Bildirim ayarlari
with st.expander("Bildirim Ayarlari", expanded=True):
    col1, col2 = st.columns(2)
    with col1:
        notify_drop = st.checkbox("Fiyat dtnde Bildirim", value=True)
        notify_target = st.checkbox("Hedef Fiyata ulatinda Bildirim", value=True)
    with col2:
        notify_all = st.checkbox("Tm deiikliklerde Bildirim")
        phone_notify = st.checkbox("Telefon Bildirimi", value=True)

# rn ekleme butonu
if st.button("rn Takibe Al", type="primary", use_container_width=True):
    try:
        if url:
            with st.spinner("rn bilgileri aliniyor..."):
                # Site tespiti
                site = "Trendyol"
                if "amazon" in url.lower():
                    site = "Amazon"
                elif "hepsiburada" in url.lower():
                    site = "Hepsiburada"
                elif "n11" in url.lower():
                    site = "N11"
                
                # Fiyat ekme
                product_name = f"rn {len(products) + 1}"
                current_price = 999.99
                initial_price = 1099.99
                
                if is_manual_price and manual_price is not None:
                    current_price = float(manual_price)
                    initial_price = float(manual_price)
                else:
                    try:
                        scraped_data = scrape_price(url, site)
                        
                        if scraped_data['success'] and scraped_data['price'] is not None:
                            current_price = float(scraped_data['price'])
                            initial_price = float(scraped_data['price'])
                            product_name = str(scraped_data['name'])
                            st.success(f"Fiyat basariyla ekildi: {current_price:.2f} TL")
                        else:
                            st.warning("Fiyat ekilemedi, varsayilan fiyat kullaniliyor")
                    except Exception as e:
                        st.error(f"Fiyat ekme hatasi: {str(e)}")
                
                # Yeni rn verisi
                new_product = {
                    'user_id': user_id,
                    'name': product_name,
                    'url': url,
                    'site': site,
                    'current_price': current_price,
                    'target_price': target_price,
                    'initial_price': initial_price,
                    'notify_drop': notify_drop,
                    'notify_target': notify_target,
                    'notify_all': notify_all,
                    'phone_notify': phone_notify,
                    'is_manual': is_manual_price
                }
                
                # Veritabanina ekle
                product_id = add_product(new_product)
                
                if product_id:
                    st.success("rn takibe alindi!")
                    time.sleep(1)
                    st.rerun()
                else:
                    st.error("rn eklenemedi!")
        else:
            st.error("Ltfen rn linki girin!")
    except Exception as e:
        st.error(f"rn eklenirken hata olustu: {str(e)}")

# rn listesi
if products:
    st.markdown('<div class="section-title">Takibe Alinan rnler</div>', unsafe_allow_html=True)
    
    # Filtreleme ve siralama
    col1, col2, col3 = st.columns(3)
    with col1:
        filter_site = st.selectbox("Site Filtrele", ["Tm"] + list(set(p['site'] for p in products)))
    with col2:
        sort_by = st.selectbox("Siralamalama", ["Eklenme Tarihi", "Fiyat (Dk)", "Fiyat (Yksek)", "En ok dn"])
    with col3:
        show_manual = st.checkbox("Sadece Manuel Fiyatli")
    
    # Filtreleme
    filtered_products = products.copy()
    if filter_site != "Tm":
        filtered_products = [p for p in filtered_products if p['site'] == filter_site]
    
    if show_manual:
        filtered_products = [p for p in filtered_products if p['is_manual']]
    
    # Siralama
    if sort_by == "Fiyat (Dk)":
        filtered_products.sort(key=lambda x: x['current_price'])
    elif sort_by == "Fiyat (Yksek)":
        filtered_products.sort(key=lambda x: x['current_price'], reverse=True)
    elif sort_by == "En ok dn":
        filtered_products.sort(key=lambda x: x['change_amount'])
    else:
        filtered_products.sort(key=lambda x: x['added_date'], reverse=True)
    
    # rn kartlari
    for product in filtered_products:
        with st.container():
            # Istatistikler
            change_color = "d" if product['change_amount'] < 0 else "" if product['change_amount'] > 0 else ""
            change_symbol = "" if product['change_amount'] >= 0 else ""
            
            # rn basligi ve bilgileri
            st.markdown(f"### {product['name']}")
            
            col1, col2, col3 = st.columns(3)
            with col1:
                st.markdown(f"** Site:** {product['site']}")
            with col2:
                if product['target_price'] > 0:
                    st.markdown(f"** Hedef:** {product['target_price']:.2f} TL")
            with col3:
                if product['is_manual']:
                    st.markdown("** Manuel Fiyat**")
            
            # Fiyat bilgileri
            col1, col2 = st.columns(2)
            with col1:
                st.metric(" Mevcut Fiyat", f"{product['current_price']:.2f} TL")
            with col2:
                st.metric(" lk Fiyat", f"{product['initial_price']:.2f} TL")
            
            # deiim bilgileri
            col1, col2 = st.columns(2)
            with col1:
                st.metric(f"{change_color} deiim", f"{product['change_amount']:+.2f} TL ({product['change_percent']:+.1f}%)")
            with col2:
                st.metric(" Takip Sresi", f"{product['days_tracked']} gn")
            
            # Tarih bilgileri
            st.markdown(f"**Son Kontrol:** {product['last_checked'][:19]}  |  **Eklenme:** {product['added_date'][:19]}")
            
            # Butonlar
            col1, col2 = st.columns(2)
            with col1:
                if st.button(f" rn Gr", key=f"view_{product['id']}"):
                    st.info(f"rn linki: {product['url']}")
            with col2:
                if product['is_manual']:
                    if st.button(f" Fiyat Gncelle", key=f"update_{product['id']}"):
                        st.info("Fiyat gncelleme zellii yakinda eklenecek!")
            
            st.markdown("---")
    
    # Basit istatistikler
    if len(filtered_products) > 0:
        st.markdown("### Fiyat Analizleri")
        
        col1, col2, col3 = st.columns(3)
        
        with col1:
            st.markdown("#### Site Dagiimi")
            site_counts = {}
            for p in filtered_products:
                site = p['site']
                if site not in site_counts:
                    site_counts[site] = 0
                site_counts[site] += 1
            
            for site, count in site_counts.items():
                st.metric(site, count)
        
        with col2:
            st.markdown("#### Fiyat Istatistikleri")
            prices = [p['current_price'] for p in filtered_products]
            if prices:
                st.metric("En Dk Fiyat", f"{min(prices):.2f} TL")
                st.metric("En Yksek Fiyat", f"{max(prices):.2f} TL")
                st.metric("Ortalama Fiyat", f"{sum(prices)/len(prices):.2f} TL")
        
        with col3:
            st.markdown("#### deiim zeti")
            changes = [p['change_amount'] for p in filtered_products]
            if changes:
                up_count = len([c for c in changes if c > 0])
                down_count = len([c for c in changes if c < 0])
                same_count = len([c for c in changes if c == 0])
                
                st.metric("Fiyati Artan", up_count)
                st.metric("Fiyati dn", down_count)
                st.metric("deimyen", same_count)
        
        # Hedef fiyat analizi
        target_products = [p for p in filtered_products if p['target_price'] > 0]
        if target_products:
            st.markdown("#### Hedef Fiyat Analizi")
            
            col1, col2 = st.columns(2)
            
            with col1:
                reached_targets = [p for p in target_products if p['current_price'] <= p['target_price']]
                st.metric("Hedefe Ulanan", len(reached_targets))
                
                if reached_targets:
                    st.success(" Tebrikler! Baz rnler hedef fiyata ulasti!")
            
            with col2:
                waiting_targets = [p for p in target_products if p['current_price'] > p['target_price']]
                st.metric("Hedefi Bekleyen", len(waiting_targets))
                
                if waiting_targets:
                    for p in waiting_targets[:3]:  # lk 3 rn
                        diff = p['current_price'] - p['target_price']
                        diff_percent = (diff / p['target_price'] * 100)
                        st.info(f" {p['name'][:20]}... hedeften %{diff_percent:.1f} uzakta")

else:
    st.info("Henüz takibe alinmis rn bulunmuyor.")

# Footer
st.markdown("---")
st.markdown("""
<div style="text-align: center; color: #64748b; padding: 20px;">
    <p> Fiyat Takip Uygulamasi - Final Versiyon</p>
    <p style="font-size: 0.8rem;">SQLite veritabanli Mobil uyumlu oklu kullanici destei</p>
</div>
""", unsafe_allow_html=True)

# Bildirim sistemi
st.markdown("""
<script>
// Bildirim sistemi
function showNotification(title, message) {
    if ('Notification' in window) {
        if (Notification.permission === 'granted') {
            new Notification(title, {
                body: message,
                icon: 'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><text y=".9em" font-size="90"></text></svg>'
            });
        } else if (Notification.permission !== 'denied') {
            Notification.requestPermission().then(permission => {
                if (permission === 'granted') {
                    new Notification(title, { body: message });
                }
            });
        }
    }
}

// Sayfa yklendiinde bildirim izni iste
document.addEventListener('DOMContentLoaded', function() {
    if ('Notification' in window && Notification.permission === 'default') {
        Notification.requestPermission();
    }
});
</script>
""", unsafe_allow_html=True)
