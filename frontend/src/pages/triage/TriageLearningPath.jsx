import { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import Layout from "../../components/Layout";
import PageHeader from "../../components/ui/PageHeader";
import Card from "../../components/ui/Card";
import Badge from "../../components/ui/Badge";
import Button from "../../components/ui/Button";
import LoadingState from "../../components/ui/LoadingState";
import EmptyState from "../../components/ui/EmptyState";
import { useToast } from "../../components/useToast";
import { generateTriageLearningPath, getTriageLearningPath } from "../../api";
import { BookOpen, AlertTriangle, RefreshCw } from "lucide-react";

export default function TriageLearningPath({ user, onLogout }) {
  const [path, setPath] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const toast = useToast();
  const navigate = useNavigate();

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const response = await getTriageLearningPath(user?.id);
        if (active) setPath(response.data);
      } catch {
        try {
          const response = await generateTriageLearningPath(user?.id);
          if (active) setPath(response.data);
        } catch {
          if (active) toast.error("学习路径生成失败，请稍后重试");
        }
      } finally {
        if (active) setLoading(false);
      }
    };
    if (user?.id) load();
    return () => { active = false; };
  }, [user?.id, toast]);

  const refreshPath = async () => {
    setRefreshing(true);
    try {
      const response = await generateTriageLearningPath(user?.id);
      setPath(response.data);
      toast.success("已按最新训练证据刷新学习路径");
    } catch {
      toast.error("学习路径刷新失败");
    } finally {
      setRefreshing(false);
    }
  };

  if (loading) return <Layout user={user} onLogout={onLogout}><LoadingState /></Layout>;
  if (!path) return <Layout user={user} onLogout={onLogout}><EmptyState title="暂无学习路径" description="完成更多训练后系统将自动生成个性化学习路径" /></Layout>;

  const profile = path.profile_snapshot?.summary || {};

  return (
    <Layout user={user} onLogout={onLogout}>
      <PageHeader
        title="个性化学习路径"
        subtitle="基于分项评分证据、严重错误和跨病例表现生成"
        icon={BookOpen}
        backTo="/triage"
        actions={<Button variant="outline" onClick={refreshPath} disabled={refreshing}><RefreshCw size={14} />{refreshing ? "刷新中" : "刷新建议"}</Button>}
      />

      <div style={{ display: "flex", alignItems: "center", gap: 6, background: "#fef2f2", border: "1px solid #fecaca", borderRadius: 8, padding: 10, marginBottom: 16, fontSize: "0.75rem", color: "#991b1b" }}>
        <AlertTriangle size={15} />仅用于教学训练，不用于真实临床分诊或临床胜任力认证。
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(160px, 1fr))", gap: 10, marginBottom: 20 }}>
        <Card><div style={{ textAlign: "center", fontSize: "0.75rem" }}>总训练<br/><b style={{ fontSize: "1.5rem" }}>{profile.total_records || 0}</b></div></Card>
        <Card><div style={{ textAlign: "center", fontSize: "0.75rem" }}>平均分<br/><b style={{ fontSize: "1.5rem", color: "#2563eb" }}>{profile.avg_score || "-"}</b></div></Card>
        <Card><div style={{ textAlign: "center", fontSize: "0.75rem" }}>准确率<br/><b style={{ fontSize: "1.5rem", color: "#16a34a" }}>{Math.round((profile.triage_accuracy || 0) * 100)}%</b></div></Card>
        <Card><div style={{ textAlign: "center", fontSize: "0.75rem" }}>低估率<br/><b style={{ fontSize: "1.5rem", color: "#dc2626" }}>{Math.round((profile.under_triage_rate || 0) * 100)}%</b></div></Card>
      </div>

      <Card title="推荐训练">
        {(path.recommendations || []).length > 0 ? (
          path.recommendations.map((rec) => {
            const firstCaseId = rec.recommended_case_ids?.[0];
            return (
            <div key={rec.id} style={{ display: "flex", alignItems: "flex-start", gap: 12, padding: "10px 0", borderBottom: "1px solid #f3f4f6" }}>
              <Badge variant={rec.priority === 1 ? "danger" : "warning"}>P{rec.priority}</Badge>
              <div style={{ flex: 1 }}>
                <div style={{ fontWeight: 600, fontSize: "0.85rem" }}>{rec.focus || rec.target || "分诊能力训练"}</div>
                <div style={{ fontSize: "0.75rem", color: "#4b5563", marginTop: 3 }}>{rec.reason}</div>
                {rec.practice_action && <div style={{ fontSize: "0.75rem", color: "#1f2937", marginTop: 5 }}>练习动作：{rec.practice_action}</div>}
                {rec.success_criteria && <div style={{ fontSize: "0.72rem", color: "#047857", marginTop: 3 }}>达标证据：{rec.success_criteria}</div>}
                {rec.recommended_case_ids?.length > 0 && <div style={{ fontSize: "0.7rem", color: "#6b7280", marginTop: 3 }}>推荐病例：{rec.recommended_case_ids.join("、")}</div>}
              </div>
              <Button size="sm" onClick={() => navigate(firstCaseId ? `/triage/training/start?case=${encodeURIComponent(firstCaseId)}` : "/triage")}>
                {firstCaseId ? "开始推荐病例" : "选择病例"}
              </Button>
            </div>
          );})
        ) : <EmptyState title="暂无推荐" description="完成更多训练后系统将分析你的薄弱环节" />}
      </Card>

      {path.profile_snapshot?.weaknesses?.length > 0 && (
        <Card title="薄弱环节" style={{ marginTop: 12 }}>
          {path.profile_snapshot.weaknesses.map((w, i) => (
            <div key={i} style={{ padding: "4px 0", fontSize: "0.8rem" }}>
              <AlertTriangle size={12} color="#d97706" /> {w.label} (缺失率: {Math.round(w.miss_rate * 100)}%)
            </div>
          ))}
        </Card>
      )}
    </Layout>
  );
}
