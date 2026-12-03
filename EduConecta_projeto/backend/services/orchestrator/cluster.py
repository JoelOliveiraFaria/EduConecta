"""Acesso ao cluster com o cliente oficial `kubernetes` (Python).

Só aqui se fala com a API do Kubernetes. Os restantes módulos recebem um objeto
com a mesma interface (etiquetas, hpa, consultar, dry_run, aplicar), o que
permite testá-los com um cluster falso.
"""

from kubernetes import client, config
from kubernetes.client.rest import ApiException

PATCH = "application/strategic-merge-patch+json"
SERVICOS = ("auth", "gateway", "orchestrator", "mongodb")


class ErroCluster(Exception):
    """A API do Kubernetes recusou ou falhou (a mensagem não leva dados sensíveis)."""


def _mensagem(erro):
    return f"O Kubernetes respondeu {erro.status}: {erro.reason}."


class ClusterKubernetes:
    def __init__(self, namespace):
        try:
            config.load_incluster_config()
        except config.ConfigException:
            config.load_kube_config()
        self.namespace = namespace
        self._apps = client.AppsV1Api()
        self._core = client.CoreV1Api()
        self._hpa = client.AutoscalingV2Api()
        self._rede = client.NetworkingV1Api()

    # --- leitura ---------------------------------------------------------
    def disponivel(self):
        # Lista só um Deployment: não exige permissões fora do namespace.
        try:
            self._apps.list_namespaced_deployment(self.namespace, limit=1)
            return True
        except Exception:
            return False

    def etiquetas(self, tipo, nome):
        try:
            return self._apps.read_namespaced_deployment(nome, self.namespace).metadata.labels or {}
        except ApiException as erro:
            if erro.status == 404:
                return None
            raise ErroCluster(_mensagem(erro)) from None

    def hpa(self, nome):
        try:
            h = self._hpa.read_namespaced_horizontal_pod_autoscaler(nome, self.namespace)
        except ApiException as erro:
            if erro.status == 404:
                return None
            raise ErroCluster(_mensagem(erro)) from None
        return {"min": h.spec.min_replicas, "max": h.spec.max_replicas}

    def consultar(self, recurso):
        seletor = "app in (" + ",".join(SERVICOS) + ")"
        try:
            if recurso == "pods":
                itens = self._core.list_namespaced_pod(self.namespace, label_selector=seletor).items
                return [{
                    "nome": p.metadata.name, "fase": p.status.phase,
                    "prontos": sum(1 for c in (p.status.container_statuses or []) if c.ready),
                    "reinicios": sum(c.restart_count for c in (p.status.container_statuses or [])),
                    "imagem": p.spec.containers[0].image,
                } for p in itens]
            if recurso == "deployments":
                itens = self._apps.list_namespaced_deployment(self.namespace).items
                return [{"nome": d.metadata.name, "pretendidas": d.spec.replicas,
                         "prontas": d.status.ready_replicas or 0} for d in itens]
            if recurso == "hpa":
                itens = self._hpa.list_namespaced_horizontal_pod_autoscaler(self.namespace).items
                return [{"nome": h.metadata.name, "min": h.spec.min_replicas, "max": h.spec.max_replicas,
                         "atuais": h.status.current_replicas} for h in itens]
            if recurso == "networkpolicies":
                itens = self._rede.list_namespaced_network_policy(self.namespace).items
                return [{"nome": n.metadata.name, "tipos": n.spec.policy_types} for n in itens]
            if recurso == "limitranges":
                itens = self._core.list_namespaced_limit_range(self.namespace).items
                return [{"nome": n.metadata.name} for n in itens]
            if recurso == "resourcequotas":
                itens = self._core.list_namespaced_resource_quota(self.namespace).items
                return [{"nome": n.metadata.name, "limite": n.spec.hard} for n in itens]
            if recurso == "events":
                itens = self._core.list_namespaced_event(self.namespace).items[-20:]
                return [{"motivo": e.reason, "objeto": e.involved_object.name, "mensagem": e.message}
                        for e in itens]
        except ApiException as erro:
            raise ErroCluster(_mensagem(erro)) from None
        raise ErroCluster(f"Recurso desconhecido: {recurso}.")

    # --- escrita ---------------------------------------------------------
    def dry_run(self, operacao):
        """Valida a operação no servidor (server-side dry-run): nada fica gravado."""
        self._executar(operacao, dry_run="All")

    def aplicar(self, operacao):
        self._executar(operacao, dry_run=None)

    def _executar(self, op, dry_run):
        ns, extra = self.namespace, ({"dry_run": dry_run} if dry_run else {})
        try:
            if op.tipo == "Deployment":
                self._apps.patch_namespaced_deployment(op.nome, ns, op.corpo, _content_type=PATCH, **extra)
            elif op.tipo == "HorizontalPodAutoscaler":
                self._upsert(
                    lambda: self._hpa.patch_namespaced_horizontal_pod_autoscaler(
                        op.nome, ns, op.corpo, _content_type=PATCH, **extra),
                    lambda: self._hpa.create_namespaced_horizontal_pod_autoscaler(ns, op.corpo, **extra), op)
            elif op.tipo == "NetworkPolicy":
                self._upsert(
                    lambda: self._rede.replace_namespaced_network_policy(op.nome, ns, op.corpo, **extra),
                    lambda: self._rede.create_namespaced_network_policy(ns, op.corpo, **extra), op)
            elif op.tipo == "LimitRange":
                self._upsert(
                    lambda: self._core.replace_namespaced_limit_range(op.nome, ns, op.corpo, **extra),
                    lambda: self._core.create_namespaced_limit_range(ns, op.corpo, **extra), op)
            elif op.tipo == "ResourceQuota":
                self._upsert(
                    lambda: self._core.replace_namespaced_resource_quota(op.nome, ns, op.corpo, **extra),
                    lambda: self._core.create_namespaced_resource_quota(ns, op.corpo, **extra), op)
            else:
                raise ErroCluster(f"Tipo não suportado: {op.tipo}.")
        except ApiException as erro:
            raise ErroCluster(_mensagem(erro)) from None

    @staticmethod
    def _upsert(atualizar, criar, op):
        """Atualiza o objeto se existir; senão cria-o."""
        try:
            atualizar()
        except ApiException as erro:
            if erro.status != 404:
                raise
            criar()
