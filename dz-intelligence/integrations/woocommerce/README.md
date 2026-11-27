# WooCommerce → DZ Intelligence

إضافة ووردبريس ترسل طلبات WooCommerce وتغييرات حالاتها تلقائياً إلى DZ Intelligence عبر الـ Webhook (خطة Business).

## التثبيت
1. اضغط مجلد `dz-intelligence-connector` في ملف zip، ثم: لوحة ووردبريس ← إضافات ← أضف جديد ← رفع.
2. فعّل الإضافة، ثم: WooCommerce ← DZ Intelligence.
3. الصق رابط الـ Webhook من DZ Intelligence (صفحة «البيانات»)، ثم اضغط «Test connection».
4. لإرسال الطلبات القديمة اضغط «Send last 12 months of orders».

## ما يُرسل
- الطلب: الرقم، التاريخ، الحالة، الاسم، الهاتف، الولاية (يقبل رموز `DZ-16` أو الاسم)، البلدية، شركة التوصيل، رسوم الشحن، حملة UTM.
- المنتجات: SKU، الاسم، الكمية، السعر، والتكلفة من حقل meta (`_dzi_cost` افتراضياً) لحساب الربح الحقيقي.

## الحالات
| WooCommerce | DZ Intelligence |
|---|---|
| pending / on-hold | pending |
| processing | confirmed |
| completed | delivered |
| refunded | returned |
| cancelled / failed | cancelled |
| حالات مخصصة شائعة (shipped، livre، retour، refused…) | تُترجم تلقائياً |

إذا كانت إضافة التوصيل عندك تستعمل حالات أخرى، عدّل المصفوفة `$map` في `map_order()`.

## ملاحظات
- الإرسال على دفعات (200 طلب) كل 5 دقائق عبر WP-Cron، وتبقى الطلبات في الطابور إذا فشل الاتصال.
- تكلفة التوصيل التي تدفعها لشركة التوصيل تُقرأ من meta `_dzi_shipping_cost` إن وُجدت، وإلا تبقى 0 (يمكن إكمالها باستيراد ملف من شركة التوصيل).
- متوافقة مع HPOS (جداول الطلبات الجديدة).
- **لم تُختبر على موقع ووردبريس حقيقي في هذه الجلسة.** تم فحص الصياغة فقط (`php -l`). جرّبها على موقع تجريبي أولاً.
