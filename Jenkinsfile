pipeline {
  agent any

  triggers {
    pollSCM('H/2 * * * *')
    cron('0 2 * * *')
  }

  environment {
    TAG = 'unset'
    REGISTRY = "${env.DOCKER_REGISTRY ?: 'localhost:5000'}"
    NAMESPACE = 'idea-validator'
  }

  stages {
    stage('Checkout') {
      steps {
        checkout scm
        script { env.TAG = sh(script: 'git rev-parse HEAD', returnStdout: true).trim() }
      }
    }

    stage('Build & Tag Images') {
      steps {
        sh '''
          for svc in gateway data orchestrator scouts tools kb analyst ideation validators scorer verdict critic agentops ui; do
            docker build -f services/$svc/Dockerfile -t ${REGISTRY}/idea-$svc:${TAG} .
          done
        '''
      }
    }

    stage('Push Images') {
      steps {
        sh './scripts/push_images.sh ${TAG} ${REGISTRY}'
      }
    }

    stage('Nightly Evaluation Gate') {
      when { triggeredBy 'TimerTrigger' }
      steps {
        sh '''
          python3 -m eval.verdicts.run_eval
          ./scripts/check_eval.sh
        '''
      }
    }

    stage('Deploy to Cluster') {
      steps {
        withCredentials([
          file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG'),
          string(credentialsId: 'postgres-password', variable: 'POSTGRES_PASSWORD'),
          string(credentialsId: 'jwt-secret', variable: 'JWT_SECRET')
        ]) {
          sh '''#!/usr/bin/env bash
            set -Eeuo pipefail
            UPDATED_DEPLOYMENTS=""
            rollback_on_error() {
              result=$?
              trap - ERR
              for deployment in $UPDATED_DEPLOYMENTS; do
                kubectl rollout undo "deployment/$deployment" -n "${NAMESPACE}" || true
                kubectl rollout status "deployment/$deployment" -n "${NAMESPACE}" --timeout=180s || true
              done
              exit "$result"
            }
            trap rollback_on_error ERR
            kubectl apply -f k8s/00-namespace.yaml
            kubectl apply -f k8s/01-configmaps-secrets.yaml
            ./scripts/create_k8s_secrets.sh "${NAMESPACE}"
            kubectl get secret app-secrets -n ${NAMESPACE}
            kubectl apply -f k8s/02-statefulsets.yaml
            kubectl apply -f k8s/03-deployments.yaml
            kubectl apply -f k8s/04-services-ingress-hpa.yaml
            kubectl apply -f k8s/05-networkpolicy.yaml
            kubectl apply -f k8s/06-cronjobs-jobs.yaml
            for svc in gateway data-service orchestrator scouts tool-layer kb analyst ideation validators scorer verdict critic agentops ui; do
              img_name=$svc
              [ "$svc" = "data-service" ] && img_name=data
              [ "$svc" = "tool-layer" ] && img_name=tools
              kubectl set image deploy/$svc $svc=${REGISTRY}/idea-$img_name:${TAG} -n ${NAMESPACE}
              UPDATED_DEPLOYMENTS="$svc $UPDATED_DEPLOYMENTS"
              kubectl rollout status deploy/$svc -n ${NAMESPACE} --timeout=180s
            done
            kubectl set image cronjob/scout-hn scout=${REGISTRY}/idea-scouts:${TAG} -n ${NAMESPACE}
            kubectl set image cronjob/scout-github scout=${REGISTRY}/idea-scouts:${TAG} -n ${NAMESPACE}
            kubectl set image cronjob/ingestion-freshness ingest=${REGISTRY}/idea-kb:${TAG} -n ${NAMESPACE}
            ./scripts/smoke_test.sh ${NAMESPACE}
            trap - ERR
          '''
        }
      }
    }

  }

  post {
    failure {
      echo 'Deployment stage rolls back changed workloads on rollout or smoke failure; verify cluster state.'
    }
  }
}
