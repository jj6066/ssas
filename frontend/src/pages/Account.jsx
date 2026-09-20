import React from "react";
import { Link } from "react-router-dom";
import { Mail, MapPin, ShieldCheck } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/AuthContext";

export default function Account() {
  const { user } = useAuth();
  const displayName = user?.full_name || user?.email?.split("@")[0] || "使用者";

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 p-4 sm:p-6 lg:p-8">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">個人中心</h1>
        <p className="mt-1 text-sm text-muted-foreground">查看會員資料並管理您的調查地點。</p>
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center gap-4">
          <div className="flex h-14 w-14 items-center justify-center rounded-full bg-primary text-xl font-semibold text-primary-foreground">
            {displayName.charAt(0).toUpperCase()}
          </div>
          <div className="min-w-0">
            <CardTitle className="truncate">{displayName}</CardTitle>
            <p className="mt-1 truncate text-sm text-muted-foreground">{user?.email}</p>
          </div>
        </CardHeader>
        <CardContent className="grid gap-3 sm:grid-cols-2">
          <div className="flex items-center gap-3 rounded-lg border p-3">
            <Mail className="h-4 w-4 text-muted-foreground" />
            <span className="truncate text-sm">{user?.email}</span>
          </div>
          <div className="flex items-center gap-3 rounded-lg border p-3">
            <ShieldCheck className="h-4 w-4 text-muted-foreground" />
            <span className="text-sm">已驗證會員</span>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-lg">
            <MapPin className="h-5 w-5" />
            調查地點
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col items-start gap-3 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-muted-foreground">管理攝影機、座標轉換、影片與安全分析資料。</p>
          <Button asChild>
            <Link to="/sites">進入調查地點</Link>
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
