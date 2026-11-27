<?php
/**
 * Plugin Name: DZ Intelligence Connector
 * Description: Sends WooCommerce orders and their status changes to DZ Intelligence (sales forecasting, order risk, delivery intelligence).
 * Version: 1.0.0
 * Requires at least: 5.8
 * Requires PHP: 7.4
 * WC requires at least: 6.0
 * Author: DZ Intelligence
 * License: GPLv2 or later
 * Text Domain: dz-intelligence
 */

if (!defined('ABSPATH')) {
    exit;
}

final class DZI_Connector
{
    const OPT = 'dzi_connector';
    const QUEUE = 'dzi_connector_queue';
    const CRON = 'dzi_connector_flush';
    const MAX_QUEUE = 2000;

    public static function init(): void
    {
        add_action('admin_menu', [__CLASS__, 'menu']);
        add_action('admin_init', [__CLASS__, 'register_settings']);
        add_action('woocommerce_new_order', [__CLASS__, 'enqueue'], 20, 1);
        add_action('woocommerce_order_status_changed', [__CLASS__, 'enqueue'], 20, 1);
        add_action(self::CRON, [__CLASS__, 'flush']);
        add_filter('cron_schedules', [__CLASS__, 'schedules']);
        add_action('admin_post_dzi_backfill', [__CLASS__, 'backfill']);
        add_action('admin_post_dzi_test', [__CLASS__, 'test_connection']);
        add_action('before_woocommerce_init', static function () {
            if (class_exists('\Automattic\WooCommerce\Utilities\FeaturesUtil')) {
                \Automattic\WooCommerce\Utilities\FeaturesUtil::declare_compatibility('custom_order_tables', __FILE__, true);
            }
        });
    }

    public static function activate(): void
    {
        if (!wp_next_scheduled(self::CRON)) {
            wp_schedule_event(time() + 60, 'dzi_five_minutes', self::CRON);
        }
    }

    public static function deactivate(): void
    {
        wp_clear_scheduled_hook(self::CRON);
    }

    public static function schedules(array $s): array
    {
        $s['dzi_five_minutes'] = ['interval' => 300, 'display' => 'Every 5 minutes (DZ Intelligence)'];
        return $s;
    }

    private static function opts(): array
    {
        $o = get_option(self::OPT, []);
        return wp_parse_args(is_array($o) ? $o : [], [
            'webhook_url' => '',
            'cost_meta' => '_dzi_cost',
            'courier_meta' => '_dzi_courier',
            'wilaya_field' => 'billing_state',
        ]);
    }

    // ------------------------------------------------------------------ settings page
    public static function menu(): void
    {
        add_submenu_page('woocommerce', 'DZ Intelligence', 'DZ Intelligence', 'manage_woocommerce', 'dz-intelligence', [__CLASS__, 'page']);
    }

    public static function register_settings(): void
    {
        register_setting('dzi_connector_group', self::OPT, [
            'type' => 'array',
            'sanitize_callback' => static function ($in) {
                $in = is_array($in) ? $in : [];
                $url = esc_url_raw(trim($in['webhook_url'] ?? ''));
                if ($url && strpos($url, 'https://') !== 0 && strpos($url, 'http://localhost') !== 0) {
                    add_settings_error(self::OPT, 'dzi_https', 'The webhook URL must use HTTPS.');
                    $url = '';
                }
                return [
                    'webhook_url' => $url,
                    'cost_meta' => sanitize_key($in['cost_meta'] ?? '_dzi_cost'),
                    'courier_meta' => sanitize_key($in['courier_meta'] ?? '_dzi_courier'),
                    'wilaya_field' => in_array($in['wilaya_field'] ?? '', ['billing_state', 'billing_city', 'shipping_state'], true)
                        ? $in['wilaya_field'] : 'billing_state',
                ];
            },
        ]);
    }

    public static function page(): void
    {
        if (!current_user_can('manage_woocommerce')) {
            return;
        }
        $o = self::opts();
        $queue = get_option(self::QUEUE, []);
        $last = get_option('dzi_connector_last', []);
        ?>
        <div class="wrap">
            <h1>DZ Intelligence</h1>
            <p>Orders are sent automatically when they are created and every time their status changes (in batches, every 5 minutes).</p>
            <form method="post" action="options.php">
                <?php settings_fields('dzi_connector_group'); ?>
                <table class="form-table" role="presentation">
                    <tr><th scope="row"><label for="dzi_url">Webhook URL</label></th>
                        <td><input id="dzi_url" type="url" class="regular-text code" name="<?php echo esc_attr(self::OPT); ?>[webhook_url]" value="<?php echo esc_attr($o['webhook_url']); ?>" placeholder="https://your-dzi-domain/api/webhook/1/xxxx">
                        <p class="description">Copy it from DZ Intelligence → Data → Webhook (Business plan).</p></td></tr>
                    <tr><th scope="row">Wilaya field</th>
                        <td><select name="<?php echo esc_attr(self::OPT); ?>[wilaya_field]">
                            <?php foreach (['billing_state', 'billing_city', 'shipping_state'] as $f): ?>
                                <option value="<?php echo esc_attr($f); ?>" <?php selected($o['wilaya_field'], $f); ?>><?php echo esc_html($f); ?></option>
                            <?php endforeach; ?></select></td></tr>
                    <tr><th scope="row">Product cost meta key</th>
                        <td><input type="text" name="<?php echo esc_attr(self::OPT); ?>[cost_meta]" value="<?php echo esc_attr($o['cost_meta']); ?>">
                        <p class="description">Product meta that holds the purchase cost (used for real profit).</p></td></tr>
                    <tr><th scope="row">Courier meta key</th>
                        <td><input type="text" name="<?php echo esc_attr(self::OPT); ?>[courier_meta]" value="<?php echo esc_attr($o['courier_meta']); ?>">
                        <p class="description">Order meta written by your delivery plugin (falls back to the shipping method name).</p></td></tr>
                </table>
                <?php submit_button(); ?>
            </form>
            <hr>
            <p><strong>Queue:</strong> <?php echo (int) count($queue); ?> order(s) waiting.
                <?php if (!empty($last)): ?> <strong>Last sync:</strong> <?php echo esc_html($last['time'] ?? ''); ?> — <?php echo esc_html($last['result'] ?? ''); ?><?php endif; ?></p>
            <form method="post" action="<?php echo esc_url(admin_url('admin-post.php')); ?>" style="display:inline-block;margin-inline-end:10px">
                <?php wp_nonce_field('dzi_test'); ?><input type="hidden" name="action" value="dzi_test">
                <?php submit_button('Test connection', 'secondary', 'submit', false); ?>
            </form>
            <form method="post" action="<?php echo esc_url(admin_url('admin-post.php')); ?>" style="display:inline-block">
                <?php wp_nonce_field('dzi_backfill'); ?><input type="hidden" name="action" value="dzi_backfill">
                <?php submit_button('Send last 12 months of orders', 'secondary', 'submit', false); ?>
            </form>
        </div>
        <?php
    }

    // ------------------------------------------------------------------ queue
    public static function enqueue($order_id): void
    {
        $order_id = absint($order_id);
        if (!$order_id) {
            return;
        }
        $q = get_option(self::QUEUE, []);
        $q = is_array($q) ? $q : [];
        $q[$order_id] = time();
        if (count($q) > self::MAX_QUEUE) {
            $q = array_slice($q, -self::MAX_QUEUE, null, true);
        }
        update_option(self::QUEUE, $q, false);
    }

    public static function flush(): void
    {
        $o = self::opts();
        if (!$o['webhook_url']) {
            return;
        }
        $q = get_option(self::QUEUE, []);
        if (!is_array($q) || !$q) {
            return;
        }
        $ids = array_slice(array_keys($q), 0, 200);
        $payload = [];
        foreach ($ids as $id) {
            $row = self::map_order((int) $id, $o);
            if ($row) {
                $payload[] = $row;
            }
        }
        $ok = true;
        if ($payload) {
            $res = self::post($o['webhook_url'], $payload);
            $ok = $res['ok'];
            update_option('dzi_connector_last', ['time' => current_time('mysql'), 'result' => $res['message']], false);
        }
        if ($ok) {
            foreach ($ids as $id) {
                unset($q[$id]);
            }
            update_option(self::QUEUE, $q, false);
        }
    }

    private static function post(string $url, array $payload): array
    {
        $resp = wp_remote_post($url, [
            'timeout' => 20,
            'headers' => ['Content-Type' => 'application/json'],
            'body' => wp_json_encode($payload),
        ]);
        if (is_wp_error($resp)) {
            return ['ok' => false, 'message' => 'Error: ' . $resp->get_error_message()];
        }
        $code = (int) wp_remote_retrieve_response_code($resp);
        $body = json_decode(wp_remote_retrieve_body($resp), true);
        if ($code >= 200 && $code < 300) {
            return ['ok' => true, 'message' => sprintf('OK — %d created, %d updated', $body['created'] ?? 0, $body['updated'] ?? 0)];
        }
        return ['ok' => $code === 422 || $code === 413 ? true : false, 'message' => 'HTTP ' . $code]; // drop batches the server rejects as invalid
    }

    // ------------------------------------------------------------------ mapping
    private static function map_order(int $id, array $o): ?array
    {
        $order = wc_get_order($id);
        if (!$order || $order->get_type() !== 'shop_order') {
            return null;
        }
        $status = $order->get_status(); // pending, processing, on-hold, completed, cancelled, refunded, failed, + custom
        $map = [
            'pending' => 'pending', 'on-hold' => 'pending', 'processing' => 'confirmed', 'completed' => 'delivered',
            'cancelled' => 'cancelled', 'refunded' => 'returned', 'failed' => 'cancelled',
            // common custom statuses of Algerian delivery plugins
            'shipped' => 'shipped', 'in-transit' => 'shipped', 'expedie' => 'shipped', 'livre' => 'delivered',
            'delivered' => 'delivered', 'returned' => 'returned', 'retour' => 'returned', 'refused' => 'returned',
        ];
        $wilaya_getter = 'get_' . $o['wilaya_field'];
        $wilaya = method_exists($order, $wilaya_getter) ? $order->{$wilaya_getter}() : $order->get_billing_state();
        if (preg_match('/^DZ-?(\d{1,2})$/i', (string) $wilaya, $m)) {
            $wilaya = (int) $m[1]; // WooCommerce DZ state codes look like "DZ-16"
        }
        $courier = $order->get_meta($o['courier_meta']);
        if (!$courier) {
            $methods = $order->get_shipping_methods();
            $first = $methods ? reset($methods) : null;
            $courier = $first ? $first->get_method_title() : '';
        }
        $stopdesk = preg_match('/stop ?desk|bureau|agence|مكتب/iu', (string) $courier) === 1;
        $items = [];
        foreach ($order->get_items() as $item) {
            /** @var WC_Order_Item_Product $item */
            $product = $item->get_product();
            $qty = max(1, (int) $item->get_quantity());
            $cost = $product ? (float) $product->get_meta($o['cost_meta']) : 0.0;
            if (!$cost && $product && $product->get_parent_id()) {
                $parent = wc_get_product($product->get_parent_id());
                $cost = $parent ? (float) $parent->get_meta($o['cost_meta']) : 0.0;
            }
            $items[] = [
                'sku' => $product && $product->get_sku() ? $product->get_sku() : 'WC-' . $item->get_product_id(),
                'name' => $item->get_name(),
                'qty' => $qty,
                'price' => round((float) $item->get_total() / $qty, 2),
                'cost' => $cost,
                'category' => $product ? self::category($product) : '',
            ];
        }
        $created = $order->get_date_created();
        return [
            'order_id' => (string) $order->get_order_number(),
            'date' => $created ? $created->date('Y-m-d H:i:s') : current_time('mysql'),
            'status' => $map[$status] ?? 'pending',
            'customer_name' => trim($order->get_billing_first_name() . ' ' . $order->get_billing_last_name()),
            'phone' => $order->get_billing_phone(),
            'wilaya' => $wilaya,
            'commune' => $order->get_billing_city(),
            'courier' => (string) $courier,
            'delivery_type' => $stopdesk ? 'stopdesk' : 'home',
            'shipping_fee' => (float) $order->get_shipping_total(),
            'shipping_cost' => (float) $order->get_meta('_dzi_shipping_cost'),
            'campaign' => (string) ($order->get_meta('_wc_order_attribution_utm_campaign') ?: ''),
            'source' => (string) ($order->get_meta('_wc_order_attribution_utm_source') ?: $order->get_created_via()),
            'items' => $items,
        ];
    }

    private static function category($product): string
    {
        $id = $product->get_parent_id() ?: $product->get_id();
        $terms = get_the_terms($id, 'product_cat');
        return ($terms && !is_wp_error($terms)) ? $terms[0]->name : '';
    }

    // ------------------------------------------------------------------ admin actions
    public static function backfill(): void
    {
        if (!current_user_can('manage_woocommerce') || !check_admin_referer('dzi_backfill')) {
            wp_die('Not allowed');
        }
        $ids = wc_get_orders(['limit' => self::MAX_QUEUE, 'return' => 'ids', 'type' => 'shop_order',
            'date_created' => '>' . (time() - 365 * DAY_IN_SECONDS), 'orderby' => 'date', 'order' => 'DESC']);
        foreach (array_reverse($ids) as $id) {
            self::enqueue($id);
        }
        wp_safe_redirect(admin_url('admin.php?page=dz-intelligence'));
        exit;
    }

    public static function test_connection(): void
    {
        if (!current_user_can('manage_woocommerce') || !check_admin_referer('dzi_test')) {
            wp_die('Not allowed');
        }
        $o = self::opts();
        $res = $o['webhook_url'] ? self::post($o['webhook_url'], []) : ['message' => 'No webhook URL'];
        update_option('dzi_connector_last', ['time' => current_time('mysql'), 'result' => 'Test: ' . $res['message']], false);
        wp_safe_redirect(admin_url('admin.php?page=dz-intelligence'));
        exit;
    }
}

register_activation_hook(__FILE__, ['DZI_Connector', 'activate']);
register_deactivation_hook(__FILE__, ['DZI_Connector', 'deactivate']);
DZI_Connector::init();
