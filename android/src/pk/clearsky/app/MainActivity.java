package pk.clearsky.app;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;

/** Shows the live ClearSky website as an app: start screen, back button and a message without internet. */
public class MainActivity extends Activity {
    private WebView web;
    private View start, offline;
    private String site;
    private boolean failed;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        site = getString(R.string.site);
        web = new WebView(this);
        web.setBackgroundColor(getColor(R.color.paper));
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);      // the website draws its charts with JavaScript
        s.setDomStorageEnabled(true);      // remembers the language
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setUserAgentString(s.getUserAgentString() + " ClearSkyApp/1.0");
        web.setWebViewClient(new Client());

        start = startScreen();
        offline = offlineScreen();
        offline.setVisibility(View.GONE);
        FrameLayout all = new FrameLayout(this);
        all.addView(web, full());
        all.addView(start, full());
        all.addView(offline, full());
        setContentView(all);
        if (saved == null || web.restoreState(saved) == null) load();
    }

    private void load() {
        failed = false;
        offline.setVisibility(View.GONE);
        start.setVisibility(View.VISIBLE);
        web.loadUrl(site);
    }

    private void showOffline() {
        failed = true;
        start.setVisibility(View.GONE);
        offline.setVisibility(View.VISIBLE);
    }

    private class Client extends WebViewClient {
        // Android 7 and newer call this method. The build uses the older Android 6 library, so no @Override.
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            Uri to = request.getUrl();
            if (Uri.parse(site).getHost().equals(to.getHost())) return false;
            try {                          // other websites open in the browser
                startActivity(new Intent(Intent.ACTION_VIEW, to));
            } catch (ActivityNotFoundException e) {
                // no browser on this device: stay in the app
            }
            return true;
        }

        @Override
        public void onPageCommitVisible(WebView view, String url) {
            if (!failed) start.setVisibility(View.GONE);
        }

        @Override
        public void onPageFinished(WebView view, String url) {
            if (!failed) start.setVisibility(View.GONE);
        }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
            if (request.isForMainFrame()) showOffline();
        }

        @Override
        public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse r) {
            if (request.isForMainFrame()) showOffline();
        }
    }

    @Override
    public void onBackPressed() {
        if (!failed && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    protected void onDestroy() {
        ((FrameLayout) web.getParent()).removeView(web);
        web.destroy();
        super.onDestroy();
    }

    // ---------- the two simple screens ----------
    private static FrameLayout.LayoutParams full() {
        return new FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT);
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private LinearLayout column(int color) {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        c.setGravity(Gravity.CENTER);
        c.setPadding(dp(32), dp(32), dp(32), dp(32));
        c.setBackgroundColor(getColor(color));
        c.setClickable(true);              // touches do not reach the page behind it
        return c;
    }

    private TextView text(String words, int size, boolean bold) {
        TextView v = new TextView(this);
        v.setText(words);
        v.setTextSize(size);
        v.setTextColor(getColor(R.color.ink));
        v.setGravity(Gravity.CENTER);
        if (bold) v.setTypeface(null, android.graphics.Typeface.BOLD);
        v.setPadding(0, dp(8), 0, dp(12));
        return v;
    }

    private View startScreen() {
        LinearLayout c = column(R.color.sky);
        ImageView icon = new ImageView(this);
        icon.setImageResource(R.mipmap.icon);
        c.addView(icon, new LinearLayout.LayoutParams(dp(120), dp(120)));
        c.addView(text("ClearSky Pakistan", 28, true));
        c.addView(new ProgressBar(this));
        return c;
    }

    private View offlineScreen() {
        LinearLayout c = column(R.color.paper);
        c.addView(text(getString(R.string.offline_title), 24, true));
        c.addView(text(getString(R.string.offline_text), 17, false));
        Button b = new Button(this);
        b.setText(R.string.retry);
        b.setAllCaps(false);
        b.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                load();
            }
        });
        c.addView(b);
        return c;
    }
}
