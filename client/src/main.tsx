import React from "react";
import ReactDOM from "react-dom/client";
import { ConfigProvider } from "antd";
import "antd/dist/reset.css";

import App from "./App";
import { ReviewPage } from "./pages/ReviewPage";
import { TracePage } from "./pages/TracePage";
import "./styles.css";

// 不引入 router：`#review` / `#traces` 是内部页，C 端聊天保持 `/`。
const hashPath = window.location.hash.replace(/^#\/?/, "").split("?")[0];
const isReview = hashPath === "review";
const isTraces = hashPath === "traces";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ConfigProvider
      theme={{
        token: {
          colorPrimary: "#2563eb",
          borderRadius: 10,
        },
      }}
    >
      {isReview ? <ReviewPage /> : isTraces ? <TracePage /> : <App />}
    </ConfigProvider>
  </React.StrictMode>,
);
