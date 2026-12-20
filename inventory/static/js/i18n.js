/**
 * VyaparSetu Multi-Language (i18n) & Localization Engine
 * Supported Languages: English (en), Hindi (hi), Marathi (mr)
 */

const translations = {
    en: {
        // Navigation Bar
        nav_brand_title: "VyaparSetu",
        nav_brand_sub: "",
        nav_pos: "POS Terminal",
        nav_inventory: "Stock Inventory & Excel Upload",
        nav_khata: "Digital Khata (Udhaari)",
        nav_analytics: "Capital Analytics",
        nav_bills: "Bill History",
        nav_expenses: "Expenses",
        nav_closing: "Close Day",
        nav_activity_log: "Audit Log",
        nav_admin: "Admin Portal",
        kyc_verified_badge: "Verified Merchant",
        kyc_failed_badge: "KYC Failed",
        kyc_pending_badge: "KYC Pending",
        nav_ai_tutorial: "How to Use (AI Video)",
        nav_store_header: "Logged-in Store",
        nav_logout: "Logout Store",
        nav_online: "ONLINE",
        nav_offline: "OFFLINE",

        // Language Selector
        lang_english: "English 🇬🇧",
        lang_hindi: "हिंदी (Hindi) 🇮🇳",
        lang_marathi: "मराठी (Marathi) 🇮🇳",

        // AI Tutorial Modal
        tutorial_title: "🎥 How to Use VyaparSetu - AI Video Tutorial Guide",
        tutorial_subtitle: "Learn how to manage billing, inventory, digital khata, and analytics in 1 minute.",
        tutorial_tab_intro: "1. Intro & Setup",
        tutorial_tab_pos: "2. Fast POS Billing",
        tutorial_tab_inventory: "3. Stock & Excel Upload",
        tutorial_tab_khata: "4. Digital Udhaar Khata",
        tutorial_tab_analytics: "5. Profit & Risk Analytics",
        tutorial_btn_play: "Play Voice Guide",
        tutorial_btn_pause: "Pause Audio",
        tutorial_btn_prev: "Previous Step",
        tutorial_btn_next: "Next Step",
        tutorial_voice_on: "Voice Narration: ON",
        tutorial_voice_off: "Voice Narration: OFF",

        // POS Page
        pos_search_placeholder: "Scan Barcode or Search Product by Name (Press F2 to focus)...",
        pos_cart_title: "Current Invoice Cart",
        pos_clear_cart: "Clear Cart",
        pos_col_item: "Item Name",
        pos_col_batch: "Batch / Exp",
        pos_col_price: "Price (₹)",
        pos_col_qty: "Qty",
        pos_col_total: "Total (₹)",
        pos_empty_cart: "Scan a barcode or search products using input above (F2)",
        pos_customer_info: "Customer Information",
        pos_cust_phone: "Phone Number (Required for Khata)",
        pos_cust_name: "Customer Name (Walk-in)",
        pos_payment_mode: "Payment Mode",
        pos_pay_cash: "Cash Payment",
        pos_pay_upi: "UPI QR Code",
        pos_pay_khata: "Add to Khata (Udhaari)",
        pos_apply_gst: "Apply GST Tax Calculation",
        pos_subtotal: "Subtotal (excl. Tax):",
        pos_gst_amount: "GST Tax Amount:",
        pos_discount: "Discount (₹):",
        pos_total_payable: "Total Amount Payable",
        pos_btn_upi_qr: "Generate Dynamic UPI QR",
        pos_btn_checkout: "Complete Billing & Print Thermal Receipt (Ctrl+Enter)",

        // Inventory Page
        inv_title: "Inventory Stock Management",
        inv_subtitle: "Manage products, monitor stock counts, add batches manually, or bulk import via Excel/CSV.",
        inv_download_sample: "Download Sample Excel Template",
        inv_upload_excel: "Upload Excel / CSV Stock Sheet",
        inv_add_product: "Add Product Manually",
        inv_delete_selected: "Delete Selected",
        inv_delete_all: "Delete All",
        inv_card_products: "Total Products",
        inv_card_units: "Total Stock Units",
        inv_card_cost: "Inventory Cost Value",
        inv_card_low: "Low Stock Items",
        inv_all_categories: "All Categories",
        sort_name_asc: "Sort: Name (A-Z)",
        sort_stock_asc: "Sort: Stock (Low-High)",
        sort_stock_desc: "Sort: Stock (High-Low)",
        sort_price_asc: "Sort: Price (Low-High)",
        sort_price_desc: "Sort: Price (High-Low)",
        inv_search_placeholder: "Search by Product Name or Barcode/SKU...",
        inv_col_name: "Product Name",
        inv_col_sku: "SKU / Barcode",
        inv_col_category: "Category",
        inv_col_unit: "Unit / Pack",
        inv_col_stock: "Total Stock",
        inv_col_selling: "Selling Price (₹)",
        inv_col_cost: "Cost Price (₹)",
        inv_col_batches: "Active Batches",
        inv_col_action: "Action",
        inv_empty: "No products found in inventory. Upload an Excel/CSV stock sheet above or add products manually.",
        inv_delete_title: "Confirm Product Delete",

        // Bill History Page
        bills_title: "Bill & Invoice History",
        bills_subtitle: "Search past bills, check automated UPI payment IDs, and reprint receipts.",
        bills_total_count: "Matching Bills",
        bills_total_revenue: "Total Billed Amount",
        bills_search_label: "Search Bill / Customer / Payment ID",
        bills_search_placeholder: "INV-..., Customer, pay_...",
        bills_mode_label: "Payment Mode",
        bills_status_label: "Payment Status",
        filter_all: "All",
        filter_from: "From",
        filter_to: "To",
        bills_col_no: "Invoice #",
        bills_col_date: "Date & Time",
        bills_col_customer: "Customer",
        bills_col_mode: "Mode",
        bills_col_status: "Status",
        bills_col_payid: "Payment ID",
        bills_col_total: "Grand Total (₹)",
        walk_in_customer: "Walk-in Customer",
        btn_reprint: "Reprint",
        bills_empty: "No bills found matching your filters.",

        // Khata Page
        khata_title: "Digital Khata (Udhaari) Ledger",
        khata_subtitle: "Track customer pending balances, accept partial or full settlements, and view per-customer history.",
        khata_filter_pending: "Pending Only",
        khata_filter_all: "All Customers",
        khata_total_outstanding: "Total Store Udhaar Outstanding",
        khata_search_placeholder: "Search customer by Name or Phone Number...",
        khata_col_cust_name: "Customer Name",
        khata_col_phone: "Phone Number",
        khata_col_balance: "Pending Udhaar (₹)",
        khata_col_whatsapp: "1-Click WhatsApp Reminder",
        khata_col_action: "Action",
        khata_btn_whatsapp: "Send WhatsApp Reminder",
        khata_btn_settle: "Settle Payment",
        btn_whatsapp_remind: "Send WhatsApp UPI Link",
        btn_history: "History",
        btn_settle_payment: "Part / Full Pay",
        khata_empty: "No customer accounts found for this filter.",
        khata_settle_title: "Receive Khata Part / Full Payment",
        khata_current_due: "Current Outstanding Balance",
        khata_amount_label: "Payment Amount Received (₹)",
        khata_notes_label: "Notes / Transaction Reference",
        khata_confirm_pay: "Record Settlement",

        // Analytics Page
        analytics_title: "Inventory Risk & Sales Analytics",
        analytics_subtitle: "Proactively identify blocked inventory capital, expiring batches, and export GST sales reports.",
        analytics_gross_rev: "Period Gross Revenue",
        analytics_gross_profit: "Gross Profit",
        analytics_expenses: "Period Expenses",
        analytics_net_profit: "Net Profit",
        analytics_profit_margin: "Profit Margin",

        // Expenses / Audit Log / Closing
        exp_title: "Store Expense Tracking",
        exp_subtitle: "Record daily & monthly recurring expenses, analyze category totals, and track Net Profit.",
        exp_btn_add: "Add Expense",
        exp_filtered_total: "Filtered Period Total",
        exp_month_total: "This Month Total Expenses",
        exp_month_note: "Includes recurring monthly items",
        exp_chart_title: "This Month By Category",
        exp_empty: "No expenses found for this date range.",
        log_title: "Activity Log & Security Audit Trail",
        log_subtitle: "Owner-only immutable log of logins, price/stock edits, bills, khata, expenses, and KYC updates.",
        log_empty: "No audit activity recorded for these filters yet.",
        closing_title: "Daily Closing Report (Close Day)",
        closing_subtitle: "Review sales, cash reconciliation, top products, lock the day, print, or share on WhatsApp.",
        closing_history_btn: "Closing History",
        closing_hist_title: "Daily Closing History",
        analytics_dead_stock: "Dead Stock Capital Blocked",
        analytics_dead_stock_sub: "Zero sales in last 30+ days",
        analytics_expiry_risk: "Expiry Risk Capital",
        analytics_expiry_risk_sub: "Batches expiring in ≤30 days",
        analytics_dead_stock_header: "Dead-Stock Risk Analyzer (30+ Days Inactive)",
        analytics_expiring_header: "Expiring Batches Analyzer (Clear FIFO First)",
        analytics_sales_report: "Sales Report",
        analytics_no_sales: "No sales recorded in the selected date range.",
        btn_apply_filter: "Apply",
        btn_export_excel: "Excel",
        btn_export_pdf: "PDF",

        // Common Buttons
        btn_search: "Search",
        btn_edit: "Edit",
        btn_delete: "Delete",
        btn_cancel: "Cancel",
        btn_save: "Save",
        btn_close: "Close"
    },
    hi: {
        // Navigation Bar
        nav_brand_title: "VyaparSetu",
        nav_brand_sub: "",
        nav_pos: "POS बिलिंग काउंटर",
        nav_inventory: "स्टॉक इन्वेंटरी और एक्सेल",
        nav_khata: "डिजिटल खाता (उधारी)",
        nav_analytics: "मुनाफा और रिपोर्ट",
        nav_bills: "बिल इतिहास",
        nav_expenses: "खर्च (Expenses)",
        nav_closing: "दिन बंद (Closing)",
        nav_activity_log: "ऑडिट लॉग",
        nav_admin: "एडमिन पोर्टल",
        kyc_verified_badge: "सत्यापित व्यापारी",
        kyc_failed_badge: "KYC विफल",
        kyc_pending_badge: "KYC लंबित",
        nav_ai_tutorial: "उपयोग कैसे करें (AI वीडियो)",
        nav_store_header: "लॉग-इन स्टोर",
        nav_logout: "लॉगआउट करें",
        nav_online: "ऑनलाइन",
        nav_offline: "ऑफलाइन",

        // Language Selector
        lang_english: "English 🇬🇧",
        lang_hindi: "हिंदी (Hindi) 🇮🇳",
        lang_marathi: "मराठी (Marathi) 🇮🇳",

        // AI Tutorial Modal
        tutorial_title: "🎥 VyaparSetu का उपयोग कैसे करें - AI वीडियो गाइड",
        tutorial_subtitle: "केवल 1 मिनट में बिलिंग, इन्वेंटरी, डिजिटल खाता और रिपोर्ट्स चलाना सीखें।",
        tutorial_tab_intro: "1. शुरुआत और परिचय",
        tutorial_tab_pos: "2. फास्ट POS बिलिंग",
        tutorial_tab_inventory: "3. स्टॉक व एक्सेल अपलोड",
        tutorial_tab_khata: "4. डिजिटल उधार खाता",
        tutorial_tab_analytics: "5. मुनाफा और रिस्क एनालिसिस",
        tutorial_btn_play: "आवाज में सुनें",
        tutorial_btn_pause: "ऑडियो रोकें",
        tutorial_btn_prev: "पिछला स्टेप",
        tutorial_btn_next: "अगला स्टेप",
        tutorial_voice_on: "आवाज (Voice): चालू",
        tutorial_voice_off: "आवाज (Voice): बंद",

        // POS Page
        pos_search_placeholder: "बारकोड स्कैन करें या प्रोडक्ट का नाम लिखें (F2 दबाएं)...",
        pos_cart_title: "वर्तमान बिल कार्ट",
        pos_clear_cart: "कार्ट खाली करें",
        pos_col_item: "सामान / आइटम",
        pos_col_batch: "बैच / एक्सपायरी",
        pos_col_price: "कीमत (₹)",
        pos_col_qty: "मात्रा (Qty)",
        pos_col_total: "कुल (₹)",
        pos_empty_cart: "ऊपर बारकोड स्कैन करें या प्रोडक्ट सर्च करें (F2)",
        pos_customer_info: "ग्राहक विवरण",
        pos_cust_phone: "मोबाइल नंबर (उधारी के लिए जरूरी)",
        pos_cust_name: "ग्राहक का नाम",
        pos_payment_mode: "भुगतान का तरीका",
        pos_pay_cash: "नकद (Cash)",
        pos_pay_upi: "UPI क्यूआर कोड (GPay/PhonePe)",
        pos_pay_khata: "खाते में जोड़ें (उधारी)",
        pos_apply_gst: "GST टैक्स लागू करें",
        pos_subtotal: "उप-योग (कर छोड़कर):",
        pos_gst_amount: "GST टैक्स राशि:",
        pos_discount: "छूट (₹):",
        pos_total_payable: "कुल भुगतान राशि",
        pos_btn_upi_qr: "डायनामिक UPI QR बनाएं",
        pos_btn_checkout: "बिल पूरा करें और रसीद प्रिंट करें (Ctrl+Enter)",

        // Inventory Page
        inv_title: "स्टॉक इन्वेंटरी प्रबंधन",
        inv_subtitle: "प्रोडक्ट्स प्रबंधित करें, स्टॉक चेक करें, नए बैच जोड़ें या एक्सेल से एक साथ अपलोड करें।",
        inv_download_sample: "सैंपल एक्सेल शीट डाउनलोड करें",
        inv_upload_excel: "एक्सेल / CSV फाइल अपलोड करें",
        inv_add_product: "नया प्रोडक्ट जोड़ें",
        inv_delete_selected: "चयनित हटाएं",
        inv_delete_all: "सभी हटाएं",
        inv_card_products: "कुल प्रोडक्ट्स",
        inv_card_units: "कुल स्टॉक यूनिट्स",
        inv_card_cost: "स्टॉक खरीद मूल्य",
        inv_card_low: "कम स्टॉक आइटम",
        inv_all_categories: "सभी श्रेणियां",
        sort_name_asc: "क्रम: नाम (A-Z)",
        sort_stock_asc: "क्रम: कम स्टॉक पहले",
        sort_stock_desc: "क्रम: अधिक स्टॉक पहले",
        sort_price_asc: "क्रम: कम कीमत पहले",
        sort_price_desc: "क्रम: अधिक कीमत पहले",
        inv_search_placeholder: "प्रोडक्ट का नाम या बारकोड/SKU से खोजें...",
        inv_col_name: "प्रोडक्ट का नाम",
        inv_col_sku: "बारकोड / SKU",
        inv_col_category: "श्रेणी (Category)",
        inv_col_unit: "इकाई / पैक",
        inv_col_stock: "कुल स्टॉक",
        inv_col_selling: "विक्री मूल्य (₹)",
        inv_col_cost: "खरीद मूल्य (₹)",
        inv_col_batches: "एक्टिव बैच",
        inv_col_action: "कार्य",
        inv_empty: "इन्व्हेंटरी में कोई प्रोडक्ट नहीं मिला। ऊपर एक्सेल अपलोड करें या नया जोड़ें।",
        inv_delete_title: "प्रोडक्ट हटाने की पुष्टि",

        // Bill History Page
        bills_title: "बिल और इनवॉइस इतिहास",
        bills_subtitle: "पुराने बिल खोजें, UPI पेमेंट आईडी देखें और रसीद दोबारा प्रिंट करें।",
        bills_total_count: "कुल बिल",
        bills_total_revenue: "कुल बिल राशि",
        bills_search_label: "बिल / ग्राहक / पेमेंट आईडी खोजें",
        bills_search_placeholder: "INV-..., ग्राहक, pay_...",
        bills_mode_label: "भुगतान का तरीका",
        bills_status_label: "भुगतान स्थिति",
        filter_all: "सभी",
        filter_from: "से",
        filter_to: "तक",
        bills_col_no: "बिल नंबर",
        bills_col_date: "तारीख और समय",
        bills_col_customer: "ग्राहक",
        bills_col_mode: "तरीका",
        bills_col_status: "स्थिति",
        bills_col_payid: "पेमेंट आईडी",
        bills_col_total: "कुल राशि (₹)",
        walk_in_customer: "वॉक-इन ग्राहक",
        btn_reprint: "प्रिंट",
        bills_empty: "इस फ़िल्टर में कोई बिल नहीं मिला।",

        // Khata Page
        khata_title: "डिजिटल खाता (उधारी) लेजर",
        khata_subtitle: "ग्राहकों की बकाया राशि ट्रैक करें, आंशिक/पूर्ण भुगतान दर्ज करें और इतिहास देखें।",
        khata_filter_pending: "केवल बकाया",
        khata_filter_all: "सभी ग्राहक",
        khata_total_outstanding: "दुकान की कुल उधारी (Pending Balance)",
        khata_search_placeholder: "नाम या मोबाइल नंबर से ग्राहक खोजें...",
        khata_col_cust_name: "ग्राहक का नाम",
        khata_col_phone: "मोबाइल नंबर",
        khata_col_balance: "बाकी उधारी (₹)",
        khata_col_whatsapp: "1-क्लिक व्हाट्सएप रिमाइंडर",
        khata_col_action: "कार्य",
        khata_btn_whatsapp: "व्हाट्सएप रिमाइंडर भेजें",
        khata_btn_settle: "हिसाब चुकता करें",
        btn_whatsapp_remind: "व्हाट्सएप लिंक भेजें",
        btn_history: "इतिहास",
        btn_settle_payment: "आंशिक / पूर्ण भुगतान",
        khata_empty: "इस फ़िल्टर में कोई ग्राहक नहीं मिला।",
        khata_settle_title: "खाता भुगतान दर्ज करें",
        khata_current_due: "वर्तमान बकाया राशि",
        khata_amount_label: "प्राप्त भुगतान राशि (₹)",
        khata_notes_label: "नोट्स / संदर्भ",
        khata_confirm_pay: "भुगतान सहेजें",

        // Analytics Page
        analytics_title: "मुनाफा और बिक्री एनालिटिक्स",
        analytics_subtitle: "अटका हुआ पैसा, एक्सपायरी स्टॉक देखें और GST बिक्री रिपोर्ट डाउनलोड करें।",
        analytics_gross_rev: "अवधि की कुल बिक्री",
        analytics_gross_profit: "सकल मुनाफा",
        analytics_expenses: "कुल खर्च",
        analytics_net_profit: "शुद्ध मुनाफा (Net Profit)",
        analytics_profit_margin: "मुनाफा मार्जिन",

        exp_title: "दुकान खर्च प्रबंधन",
        exp_subtitle: "दैनिक और मासिक खर्च दर्ज करें और शुद्ध मुनाफा ट्रैक करें।",
        exp_btn_add: "नया खर्च जोड़ें",
        exp_filtered_total: "फ़िल्टर अवधि खर्च",
        exp_month_total: "इस महीने का कुल खर्च",
        exp_month_note: "मासिक आवर्ती खर्च शामिल",
        exp_chart_title: "इस महीने श्रेणीवार खर्च",
        exp_empty: "इस अवधि में कोई खर्च नहीं मिला।",
        log_title: "गतिविधि लॉग (ऑडिट ट्रेल)",
        log_subtitle: "लॉगिन, कीमत/स्टॉक बदलाव, बिल और खर्च का सुरक्षित लॉग (केवल मालिक के लिए)।",
        log_empty: "कोई गतिविधि लॉग नहीं मिला।",
        closing_title: "दैनिक क्लोजिंग रिपोर्ट (Close Day)",
        closing_subtitle: "दिन की बिक्री, नकद मिलान देखें, दिन लॉक करें और व्हाट्सएप पर भेजें।",
        closing_history_btn: "क्लोजिंग इतिहास",
        closing_hist_title: "दैनिक क्लोजिंग इतिहास",
        analytics_dead_stock: "अटका हुआ सामान (Dead Stock)",
        analytics_dead_stock_sub: "पिछले 30+ दिनों से शून्य बिक्री",
        analytics_expiry_risk: "एक्सपायरी रिस्क राशि",
        analytics_expiry_risk_sub: "30 दिनों में एक्सपायर होने वाला स्टॉक",
        analytics_dead_stock_header: "अटके हुए सामान का विश्लेषण (30+ दिन पुराना)",
        analytics_expiring_header: "जल्द एक्सपायर होने वाले बैच (पहले बेचें)",
        analytics_sales_report: "बिक्री रिपोर्ट",
        analytics_no_sales: "चयनित तिथियों में कोई बिक्री नहीं हुई।",
        btn_apply_filter: "लागू करें",
        btn_export_excel: "एक्सेल",
        btn_export_pdf: "PDF",

        // Common Buttons
        btn_search: "खोजें",
        btn_edit: "संपादित करें",
        btn_delete: "हटाएं",
        btn_cancel: "रद्द करें",
        btn_save: "सुरक्षित करें",
        btn_close: "बंद करें"
    },
    mr: {
        // Navigation Bar
        nav_brand_title: "VyaparSetu",
        nav_brand_sub: "",
        nav_pos: "POS बिलिंग काउंटर",
        nav_inventory: "स्टॉक इन्व्हेंटरी आणि एक्सेल",
        nav_khata: "डिजिटल खाते (उधारी)",
        nav_analytics: "नफा आणि रिपोर्ट",
        nav_bills: "बिल इतिहास",
        nav_expenses: "खर्च (Expenses)",
        nav_closing: "दिवस बंद (Closing)",
        nav_activity_log: "ऑडिट लॉग",
        nav_admin: "ॲडमिन पोर्टल",
        kyc_verified_badge: "सत्यापित व्यापारी",
        kyc_failed_badge: "KYC अयशस्वी",
        kyc_pending_badge: "KYC प्रलंबित",
        nav_ai_tutorial: "वापर कसा करावा (AI व्हिडिओ)",
        nav_store_header: "लॉग-इन दुकान",
        nav_logout: "लॉगआउट करा",
        nav_online: "ऑनलाइन",
        nav_offline: "ऑफलाइन",

        // Language Selector
        lang_english: "English 🇬🇧",
        lang_hindi: "हिंदी (Hindi) 🇮🇳",
        lang_marathi: "मराठी (Marathi) 🇮🇳",

        // AI Tutorial Modal
        tutorial_title: "🎥 VyaparSetu चा वापर कसा करावा - AI व्हिडिओ मार्गदर्शक",
        tutorial_subtitle: "फक्त १ मिनिटात बिलिंग, इन्व्हेंटरी, डिजिटल खाते आणि रिपोर्ट्स चालवायला शिका.",
        tutorial_tab_intro: "1. सुरुवात व परिचय",
        tutorial_tab_pos: "2. जलद POS बिलिंग",
        tutorial_tab_inventory: "3. स्टॉक व एक्सेल अपलोड",
        tutorial_tab_khata: "4. डिजिटल उधार खाते",
        tutorial_tab_analytics: "5. नफा व रिस्क ॲनालिटिक्स",
        tutorial_btn_play: "आवाजात ऐका",
        tutorial_btn_pause: "ऑडिओ थांबवा",
        tutorial_btn_prev: "मागील स्टेप",
        tutorial_btn_next: "पुढील स्टेप",
        tutorial_voice_on: "आवाज (Voice): चालू",
        tutorial_voice_off: "आवाज (Voice): बंद",

        // POS Page
        pos_search_placeholder: "बारकोड स्कॅन करा किंवा वस्तूचे नाव टाका (F2 दाबा)...",
        pos_cart_title: "चालू बिल कार्ट",
        pos_clear_cart: "कार्ट रिकामे करा",
        pos_col_item: "वस्तूचे नाव",
        pos_col_batch: "बॅच / एक्सपायरी",
        pos_col_price: "किंमत (₹)",
        pos_col_qty: "प्रमाण (Qty)",
        pos_col_total: "एकूण (₹)",
        pos_empty_cart: "वर बारकोड स्कॅन करा किंवा प्रॉडक्ट शोधा (F2)",
        pos_customer_info: "ग्राहकाची माहिती",
        pos_cust_phone: "मोबाईल नंबर (उधारीसाठी आवश्यक)",
        pos_cust_name: "ग्राहकाचे नाव",
        pos_payment_mode: "पैसे देण्याचा प्रकार",
        pos_pay_cash: "रोख (Cash)",
        pos_pay_upi: "UPI क्यूआर कोड (GPay/PhonePe)",
        pos_pay_khata: "खात्यात टाका (उधारी)",
        pos_apply_gst: "GST कर लागू करा",
        pos_subtotal: "एकूण (कर वगळून):",
        pos_gst_amount: "GST कर रक्कम:",
        pos_discount: "सूट (₹):",
        pos_total_payable: "एकूण देय रक्कम",
        pos_btn_upi_qr: "डायनॅमिक UPI QR तयार करा",
        pos_btn_checkout: "बिल पूर्ण करा व पावती प्रिंट करा (Ctrl+Enter)",

        // Inventory Page
        inv_title: "स्टॉक इन्व्हेंटरी व्यवस्थापन",
        inv_subtitle: "प्रॉडक्ट्स व्यवस्थापित करा, स्टॉक तपासा, नवीन बॅच जोडा किंवा एक्सेल वरून एकदम अपलोड करा.",
        inv_download_sample: "सैंपल एक्सेल शीट डाउनलोड करा",
        inv_upload_excel: "एक्सेल / CSV फाईल अपलोड करा",
        inv_add_product: "नवीन प्रॉडक्ट जोडा",
        inv_delete_selected: "निवडलेले हटवा",
        inv_delete_all: "सर्व हटवा",
        inv_card_products: "एकूण प्रॉडक्ट्स",
        inv_card_units: "एकूण स्टॉक युनिट्स",
        inv_card_cost: "स्टॉक खरेदी मूल्य",
        inv_card_low: "कमी स्टॉक आयटम",
        inv_all_categories: "सर्व प्रकार (Categories)",
        sort_name_asc: "क्रम: नाव (A-Z)",
        sort_stock_asc: "क्रम: कमी स्टॉक आधी",
        sort_stock_desc: "क्रम: जास्त स्टॉक आधी",
        sort_price_asc: "क्रम: कमी किंमत आधी",
        sort_price_desc: "क्रम: जास्त किंमत आधी",
        inv_search_placeholder: "प्रॉडक्टचे नाव किंवा बारकोड/SKU ने शोधा...",
        inv_col_name: "प्रॉडक्टचे नाव",
        inv_col_sku: "बारकोड / SKU",
        inv_col_category: "वर्ग (Category)",
        inv_col_unit: "एकक / पॅक",
        inv_col_stock: "एकूण स्टॉक",
        inv_col_selling: "विक्री किंमत (₹)",
        inv_col_cost: "खरेदी किंमत (₹)",
        inv_col_batches: "ॲक्टिव्ह बॅच",
        inv_col_action: "कृती",
        inv_empty: "इन्व्हेंटरीमध्ये कोणतेही प्रॉडक्ट सापडले नाही. वरून एक्सेल अपलोड करा किंवा नवीन जोडा.",
        inv_delete_title: "प्रॉडक्ट हटवण्याची खात्री करा",

        // Bill History Page
        bills_title: "बिल व पावती इतिहास",
        bills_subtitle: "जुने बिल शोधा, UPI पेमेंट आयडी तपासा आणि पावती पुन्हा प्रिंट करा.",
        bills_total_count: "जुळणारी बिले",
        bills_total_revenue: "एकूण बिल रक्कम",
        bills_search_label: "बिल / ग्राहक / पेमेंट आयडी शोधा",
        bills_search_placeholder: "INV-..., ग्राहक, pay_...",
        bills_mode_label: "पेमेंट पद्धत",
        bills_status_label: "पेमेंट स्थिती",
        filter_all: "सर्व",
        filter_from: "पासून",
        filter_to: "पर्यंत",
        bills_col_no: "बिल क्रमांक",
        bills_col_date: "तारीख व वेळ",
        bills_col_customer: "ग्राहक",
        bills_col_mode: "पद्धत",
        bills_col_status: "स्थिती",
        bills_col_payid: "पेमेंट आयडी",
        bills_col_total: "एकूण रक्कम (₹)",
        walk_in_customer: "थेट ग्राहक (Walk-in)",
        btn_reprint: "पुन्हा प्रिंट",
        bills_empty: "या फिल्टरनुसार कोणतेही बिल सापडले नाही.",

        // Khata Page
        khata_title: "डिजिटल खाते (उधारी) नोंदवही",
        khata_subtitle: "ग्राहकांची बाकी उधारी ट्रॅक करा, अर्धवट किंवा पूर्ण जमा नोंदवा आणि इतिहास पहा.",
        khata_filter_pending: "फक्त बाकी उधारी",
        khata_filter_all: "सर्व ग्राहक",
        khata_total_outstanding: "दुकानाची एकूण उधारी (Pending Balance)",
        khata_search_placeholder: "नाव किंवा मोबाईल नंबरने ग्राहक शोधा...",
        khata_col_cust_name: "ग्राहकाचे नाव",
        khata_col_phone: "मोबाईल नंबर",
        khata_col_balance: "बाकी उधारी (₹)",
        khata_col_whatsapp: "१-क्लिक व्हॉट्सॲप रिमाइंडर",
        khata_col_action: "कृती",
        khata_btn_whatsapp: "व्हॉट्सॲप रिमाइंडर पाठवा",
        khata_btn_settle: "हिशोब पूर्ण करा",
        btn_whatsapp_remind: "व्हॉट्सॲप पेमेंट लिंक",
        btn_history: "इतिहास",
        btn_settle_payment: "अर्धे / पूर्ण पैसे भरा",
        khata_empty: "या फिल्टरमध्ये कोणतेही ग्राहक खाते सापडले नाही.",
        khata_settle_title: "उधारी पैसे जमा नोंदवा",
        khata_current_due: "सध्याची बाकी रक्कम",
        khata_amount_label: "मिळालेली रक्कम (₹)",
        khata_notes_label: "नोंद / तपशील",
        khata_confirm_pay: "जमा नोंदवा",

        // Analytics Page
        analytics_title: "नफा आणि विक्री रिस्क ॲनालिटिक्स",
        analytics_subtitle: "अडकलेला पैसा, एक्सपायरी माल पहा आणि GST विक्री रिपोर्ट Excel/PDF मध्ये डाउनलोड करा.",
        analytics_gross_rev: "कालावधीतील एकूण विक्री",
        analytics_gross_profit: "ढोबळ नफा (Gross)",
        analytics_expenses: "एकूण खर्च",
        analytics_net_profit: "निव्वळ नफा (Net Profit)",
        analytics_profit_margin: "नफा मार्जिन",

        exp_title: "दुकान खर्च नोंदवही",
        exp_subtitle: "दैनिक व मासिक खर्च नोंदवा, प्रकारानुसार खर्च पहा आणि निव्वळ नफा तपासा.",
        exp_btn_add: "नवीन खर्च जोडा",
        exp_filtered_total: "निवडलेल्या काळातील खर्च",
        exp_month_total: "या महिन्याचा एकूण खर्च",
        exp_month_note: "मासिक नियमित खर्चासह",
        exp_chart_title: "या महिन्याचा प्रकारानुसार खर्च",
        exp_empty: "या कालावधीत कोणताही खर्च सापडला नाही.",
        log_title: "क्रियाकलाप नोंद (ऑडिट लॉग)",
        log_subtitle: "लॉगिन, किंमत/स्टॉक बदल, बिल, उधारी आणि खर्चाची सुरक्षित नोंद (फक्त मालकासाठी).",
        log_empty: "या फिल्टरसाठी कोणतीही नोंद नाही.",
        closing_title: "दैनिक क्लोजिंग रिपोर्ट (Close Day)",
        closing_subtitle: "विक्री, रोख रक्कम मोजणी, टॉप उत्पादने तपासा आणि दिवस लॉक करून व्हॉट्सॲपवर पाठवा.",
        closing_history_btn: "क्लोजिंग इतिहास",
        closing_hist_title: "दैनिक क्लोजिंग इतिहास",
        analytics_dead_stock: "अडकलेला माल (Dead Stock)",
        analytics_dead_stock_sub: "गेल्या ३०+ दिवसांत शून्य विक्री",
        analytics_expiry_risk: "एक्सपायरी रिस्क रक्कम",
        analytics_expiry_risk_sub: "३० दिवसांत एक्सपायर होणारा स्टॉक",
        analytics_dead_stock_header: "अडकलेल्या मालाचे विश्लेषण (३०+ दिवस जुना)",
        analytics_expiring_header: "लवकर एक्सपायर होणाऱ्या बॅच (आधी विका)",
        analytics_sales_report: "विक्री अहवाल (Sales Report)",
        analytics_no_sales: "निवडलेल्या तारखांमध्ये कोणतीही विक्री नोंदवली नाही.",
        btn_apply_filter: "लागू करा",
        btn_export_excel: "एक्सेल",
        btn_export_pdf: "PDF",

        // Common Buttons
        btn_search: "शोधा",
        btn_edit: "बदल करा",
        btn_delete: "हटवा",
        btn_cancel: "रद्द करा",
        btn_save: "साठवा",
        btn_close: "बंद करा"
    }
};

/**
 * Get current language setting (default: 'en')
 */
function getCurrentLang() {
    return localStorage.getItem('vyapaarsetu_lang') || localStorage.getItem('isbms_lang') || 'en';
}

/**
 * Switch Application Language
 */
function setLanguage(lang) {
    if (!translations[lang]) lang = 'en';
    localStorage.setItem('vyapaarsetu_lang', lang);
    localStorage.setItem('isbms_lang', lang);
    document.documentElement.lang = lang;

    // Update active state in UI selectors if present
    document.querySelectorAll('.lang-select-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.lang === lang);
    });

    const dict = translations[lang];

    // Update text content for elements with data-i18n
    document.querySelectorAll('[data-i18n]').forEach(el => {
        const key = el.getAttribute('data-i18n');
        if (dict[key]) {
            el.innerText = dict[key];
        }
    });

    // Update placeholders for inputs with data-i18n-placeholder
    document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
        const key = el.getAttribute('data-i18n-placeholder');
        if (dict[key]) {
            el.setAttribute('placeholder', dict[key]);
        }
    });

    // Trigger AI tutorial language sync if open
    if (typeof window.syncTutorialLanguage === 'function') {
        window.syncTutorialLanguage(lang);
    }
}

/**
 * Translation helper function
 */
function t(key) {
    const lang = getCurrentLang();
    return (translations[lang] && translations[lang][key]) || (translations['en'] && translations['en'][key]) || key;
}

// Auto Initialize Language on Page Load
document.addEventListener('DOMContentLoaded', () => {
    setLanguage(getCurrentLang());
});
